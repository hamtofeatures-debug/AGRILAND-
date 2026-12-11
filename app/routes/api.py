import json

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_login import current_user

from app import db
from app.models import Assessment, InvestmentScenario, Plot, SoilReading
from app.models.sampling import Device, SamplingPoint
from app.security import (CURRENCIES, admin_required, clean_text, client_ip, csrf_guard,
                          generate_device_key, get_owned_plot, get_owned_point, json_error, latest_usable_soil, limiter,
                          missing_soil_inputs, owned_plot_ids, parse_float, plots_query_for_user,
                          too_many, validate_crop, validate_currency, validate_geojson_polygon,
                          validate_soil_payload)
from app.services.area_calculator import calculate_polygon_metrics
from app.services.audit import log_action
from app.services import calibration as calsvc
from app.services import climate as climatesvc
from app.services import workflow as workflowsvc
from app.services.ids import new_codes
from app.services.financial_engine import (CURRENCY, INVEST_MAX_PAYBACK_YEARS, INVEST_MIN_ROI,
                                           calculate_investment, recommendation)
from app.services.geo_utils import gps_assessment, valid_fix
from app.services.verification import auto_verify
from app.services.suitability_engine import (CROP_REQUIREMENTS, attach_config_meta,
                                             evaluate_suitability, plain_limiting_message)
from app.utils import utcnow

api_bp = Blueprint('api', __name__)

SPORA_MAX_CHARS = 2000


@api_bp.before_request
def require_account_and_csrf():
    """Default-deny for the whole API: login for everything except /config, CSRF on writes."""
    if request.endpoint == 'api.app_config':
        return None
    if not current_user.is_authenticated:
        return json_error(401, 'login_required', 'Create an account or log in to use AGRILAND.')
    return csrf_guard()


def _iso(dt):
    return dt.isoformat() if dt else None


@api_bp.route('/config')
def app_config():
    return jsonify({
        'default_lat': current_app.config['DEFAULT_LAT'],
        'default_lng': current_app.config['DEFAULT_LNG'],
        'default_zoom': current_app.config['DEFAULT_ZOOM'],
        'region_name': current_app.config['DEFAULT_REGION_NAME'],
        'app_name': current_app.config['APP_NAME'],
        'google_client_id': current_app.config.get('GOOGLE_CLIENT_ID') or '',
    })


# ---------------------------------------------------------------- plots

@api_bp.route('/plots', methods=['GET'])
def list_plots():
    plots = (Plot.query.filter_by(user_id=current_user.id)
             .order_by(Plot.created_at.desc()).limit(100).all())
    return jsonify([{
        'id': p.id, 'name': p.name, 'owner_name': p.owner_name,
        'country': p.country, 'region': p.region, 'subregion': p.subregion,
        'parish': p.parish, 'village': p.village, 'parcel_code': p.parcel_code, 'assessment_ref': p.assessment_ref,
        'area_ha': p.area_ha, 'area_acres': p.area_acres,
        'perimeter_m': p.perimeter_m, 'status': p.status, 'created_at': _iso(p.created_at),
    } for p in plots])


@api_bp.route('/plots', methods=['POST'])
def save_plot():
    cfg = current_app.config
    data = request.get_json(silent=True) or {}
    ok, geom = validate_geojson_polygon(data.get('geometry'), cfg['MAX_POLYGON_POINTS'])
    if not ok:
        return json_error(400, 'invalid_geometry', geom)
    if Plot.query.filter_by(user_id=current_user.id).count() >= cfg['MAX_PLOTS_PER_USER']:
        return json_error(400, 'limit_reached', 'Parcel limit reached for this account.')

    ring = geom['coordinates'][0]
    metrics = calculate_polygon_metrics(ring[:-1])   # server computes; client numbers are ignored
    if metrics['hectares'] <= 0:
        return json_error(400, 'invalid_geometry', 'Parcel has no area. Check the corner positions.')
    lngs, lats = [p[0] for p in ring[:-1]], [p[1] for p in ring[:-1]]

    plot = Plot(
        user_id=current_user.id,
        name=clean_text(data.get('name'), 150, 'Unnamed parcel'),
        owner_name=clean_text(data.get('owner_name'), 150) or current_user.name,
        country=clean_text(data.get('country'), 100),
        region=clean_text(data.get('region'), 100),
        subregion=clean_text(data.get('subregion'), 100),
        parish=clean_text(data.get('parish'), 100),
        village=clean_text(data.get('village'), 100),
        purpose=clean_text(data.get('purpose'), 120, 'Agricultural investment'),
        geometry=json.dumps(geom),
        center_lat=sum(lats) / len(lats),
        center_lng=sum(lngs) / len(lngs),
        area_ha=metrics['hectares'], area_acres=metrics['acres'], perimeter_m=metrics['perimeter'],
    )
    for _ in range(5):                                   # human-readable codes, unique
        plot.parcel_code, plot.assessment_ref = new_codes(plot.region or plot.country)
        if not Plot.query.filter_by(parcel_code=plot.parcel_code).first():
            break
    db.session.add(plot)
    db.session.commit()

    # Climate from the parcel's location. Best effort: the parcel is already saved, so a failure here
    # only means the climate stays "Not available" (never a guessed value).
    try:
        status, crow, cmsg = climatesvc.autofill_climate(plot)
    except Exception:
        db.session.rollback()
        status, crow, cmsg = 'unavailable', None, 'The climate lookup failed. Try "Fill from location" later.'
    return jsonify({'success': True, 'plot_id': plot.id, 'area_ha': plot.area_ha,
                    'parcel_code': plot.parcel_code, 'assessment_ref': plot.assessment_ref,
                    'climate_status': status, 'climate_message': cmsg,
                    'climate': climatesvc.climate_json(crow)})


@api_bp.route('/plots/<int:plot_id>')
def get_plot(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot_id)
    return jsonify({
        'id': plot.id, 'name': plot.name, 'owner_name': plot.owner_name,
        'country': plot.country, 'region': plot.region, 'subregion': plot.subregion,
        'parish': plot.parish, 'village': plot.village, 'parcel_code': plot.parcel_code,
        'assessment_ref': plot.assessment_ref, 'purpose': plot.purpose,
        'geometry': json.loads(plot.geometry) if plot.geometry else None,
        'area_ha': plot.area_ha, 'area_acres': plot.area_acres, 'perimeter_m': plot.perimeter_m,
        'center_lat': plot.center_lat, 'center_lng': plot.center_lng,
        'soil': {
            'ph': soil.ph, 'nitrogen': soil.nitrogen, 'phosphorus': soil.phosphorus,
            'potassium': soil.potassium, 'moisture': soil.moisture,
            'organic_matter': soil.organic_matter, 'texture': soil.texture,
            'soil_depth_cm': soil.soil_depth_cm, 'drainage': soil.drainage, 'source': soil.source,
        } if soil else None,
    })


# ---------------------------------------------------------------- soil

@api_bp.route('/plots/<int:plot_id>/soil', methods=['GET'])
def list_soil(plot_id):
    from app.models.sampling import SamplingPoint
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    rows = (SoilReading.query.filter_by(plot_id=plot_id)
            .order_by(SoilReading.recorded_at.desc(), SoilReading.id.desc()).limit(40).all())
    codes = {p.id: p.point_code for p in SamplingPoint.query.filter_by(plot_id=plot_id).all()}
    return jsonify({'success': True, 'readings': [{
        'id': r.id, 'ph': r.ph, 'nitrogen': r.nitrogen, 'phosphorus': r.phosphorus,
        'potassium': r.potassium, 'moisture': r.moisture, 'temperature_c': r.temperature_c,
        'ec_ds_m': r.ec_ds_m, 'texture': r.texture, 'drainage': r.drainage, 'soil_depth_cm': r.soil_depth_cm,
        'device_id': r.device_id, 'measurement_mode': r.measurement_mode,
        'quality_status': r.quality_status, 'verification_notes': r.verification_notes,
        'connection_source': r.connection_source, 'source': r.source, 'is_lab_verified': r.is_lab_verified,
        'point_id': r.sampling_point_id, 'point_code': codes.get(r.sampling_point_id),
        'distance_to_point_m': r.distance_to_point_m,
        'gps_lat': r.gps_lat, 'gps_lng': r.gps_lng, 'recorded_at': _iso(r.recorded_at),
    } for r in rows]})


@api_bp.route('/plots/<int:plot_id>/soil', methods=['POST'])
def save_soil(plot_id):
    """Save a typed / phone-relayed / lab reading.

    These can be at best 'Provisional': only a reading uploaded by the SoilScan itself over the
    device API (key + calibration certificate + GPS at the planned point) is verified automatically.
    """
    from app.models.sampling import Device
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    body = request.get_json(silent=True)
    ok, cleaned = validate_soil_payload(body)
    if not ok:
        return json_error(400, 'invalid', cleaned)

    point = None
    raw_point = (body or {}).get('point_id')
    if raw_point not in (None, ''):
        point = get_owned_point(raw_point, plot)
        if point is None:
            return json_error(400, 'invalid', 'That sampling point does not belong to this parcel.')

    device = None
    code = cleaned.pop('device_id', None)
    if code:
        device = Device.query.filter_by(device_code=code).first()
        if device and not current_user.is_admin and device.owner_id != current_user.id:
            device = None            # someone else's device: do not link it
    mode = cleaned['measurement_mode']
    if mode in ('Direct Probe', 'Prepared Solution') and not device:
        return json_error(400, 'device_required',
                          'Link a registered SoilScan device (Scanner tab) to save a probe reading, '
                          'or choose Manual entry.')

    dstate = calsvc.device_state(device) if device else None
    geo = (gps_assessment(point, cleaned.get('gps_lat'), cleaned.get('gps_lng'), cleaned.get('gps_accuracy_m'))
           if point else {'distance_m': None, 'notes': [], 'downgrade': False, 'no_point': True})
    outcome = auto_verify(cleaned, via_device_api=False, calibrated=bool(dstate and dstate['ok']), geo=geo)

    reading = SoilReading(
        plot_id=plot.id, sampling_point_id=point.id if point else None, **cleaned,
        device_id=device.device_code if device else None,
        calibration_status=dstate['state'] if dstate else None,
        calibration_id=dstate['calibration'].id if dstate and dstate['ok'] else None,
        quality_status=outcome['status'], verification_notes=outcome['notes'],
        distance_to_point_m=geo['distance_m'],
        source=f'{mode} (device {device.device_code})' if device else mode,
        is_lab_verified=False,
    )
    db.session.add(reading)
    if point and outcome['status'] in ('Validated', 'Provisional'):
        point.status = 'Sampled'
    db.session.commit()
    return jsonify({'success': True, 'reading_id': reading.id,
                    'quality_status': reading.quality_status, 'verified': outcome['verified'],
                    'notes': outcome['notes'], 'distance_to_point_m': geo['distance_m'],
                    'message': 'Soil reading saved.'})


@api_bp.route('/soil-readings/<int:reading_id>/verify', methods=['POST'])
@admin_required
def verify_soil_reading(reading_id):
    data = request.get_json(silent=True) or {}
    decision = str(data.get('decision') or data.get('status') or '').title()
    if decision not in ('Approved', 'Rejected', 'Validated', 'Warning'):
        return json_error(400, 'invalid', 'decision must be Approved, Rejected, Validated or Warning')
    reading = db.get_or_404(SoilReading, reading_id)
    if decision == 'Approved':
        decision = 'Validated'
    reading.quality_status = decision
    reading.is_lab_verified = decision == 'Validated'
    note = clean_text(data.get('note'), 200)
    reading.verification_notes = (f'{decision} by administrator' + (f': {note}' if note else '') +
                                  (f' (system said: {reading.verification_notes})' if reading.verification_notes else ''))[:1000]
    db.session.commit()
    log_action(current_user.id, 'verify_soil', f'reading={reading_id} -> {decision}')
    return jsonify({'success': True, 'quality_status': reading.quality_status})


# ---------------------------------------------------------------- assessment

@api_bp.route('/plots/<int:plot_id>/assess', methods=['POST'])
def assess(plot_id):
    """Stage 6: FAO suitability of the parcel for one crop. (Costs and ROI are stage 8: /investment.)"""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    crop = validate_crop(data.get('crop'), CROP_REQUIREMENTS)
    if not crop:
        return json_error(400, 'invalid', 'Unknown crop.')
    soil = latest_usable_soil(plot_id)
    missing = missing_soil_inputs(soil)
    if missing:
        return json_error(422, 'insufficient_data',
                          'Not enough soil data for an assessment. Missing: ' + ', '.join(missing) + '.')

    climate = climatesvc.ensure_climate(plot)     # tries the parcel location once if rainfall is still unknown
    suit = attach_config_meta(evaluate_suitability(crop, soil, climate))

    assessment = Assessment(
        plot_id=plot_id, crop=crop,
        suitability_class=suit['suitability_class'], score=suit['score'],
        limiting_qualities=json.dumps(suit.get('qualities')),
        recommendations=suit.get('recommendations'),
        report_json=json.dumps({'suitability': suit}), method=suit.get('method'),
    )
    db.session.add(assessment)
    db.session.commit()

    limiting = suit.get('most_limiting')
    suit = dict(suit)
    suit['most_limiting'] = limiting
    suit['limiting_plain'] = plain_limiting_message(limiting, suit.get('suitability_class'))
    suit['soil_quality_status'] = soil.quality_status
    unverified = soil.readings_used - soil.readings_validated
    suit['soil_trust_note'] = (
        f'All {soil.readings_used} reading(s) were verified by the system.' if not unverified else
        f'{unverified} of {soil.readings_used} reading(s) are not verified. Confirm before big investment decisions.')
    suit['climate'] = climatesvc.climate_json(climate)
    if climate is not None and climate.source == climatesvc.SOURCE_POWER and climate.avg_annual_rainfall_mm is not None:
        suit['climate_note'] = ('Rainfall comes from a regional long-term average (about 55 km grid), not measured on your '
                                'parcel. If you know your local rainfall, enter it in the climate step.')
    suit['points_used'] = soil.points_used
    suit['points_planned'] = soil.points_planned
    if suit.get('unreviewed_ranges'):
        suit['range_note'] = ('Rainfall / depth ranges for this crop are general values that have not been '
                              'reviewed yet. Check them with an extension officer.')
    return jsonify({'success': True, 'assessment_id': assessment.id, 'suitability': suit,
                    'next_step': 'enterprise'})


@api_bp.route('/plots/<int:plot_id>/assessments')
def list_assessments(plot_id):
    """Assessed crops of this parcel (newest per crop first): what the later steps can build on."""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    rows = Assessment.query.filter_by(plot_id=plot.id).order_by(Assessment.created_at.desc(), Assessment.id.desc()).all()
    seen, out = set(), []
    for a in rows:
        if a.crop in seen:
            continue
        seen.add(a.crop)
        out.append({'id': a.id, 'crop': a.crop, 'suitability_class': a.suitability_class, 'score': a.score,
                    'created_at': _iso(a.created_at)})
    return jsonify({'success': True, 'assessments': out})


# ---------------------------------------------------------------- investment (stage 8)

def _investment_json(inv, suitability_class=None):
    text, level = recommendation(inv.roi_percent, inv.payback_years, suitability_class)
    return {
        'id': inv.id, 'crop': inv.crop, 'currency': inv.currency or CURRENCY, 'assessment_id': inv.assessment_id,
        'land_prep_cost': inv.land_prep_cost, 'inputs_cost': inv.inputs_cost, 'labour_cost': inv.labour_cost,
        'equipment_cost': inv.equipment_cost, 'total_investment': inv.total_investment,
        'expected_yield_t': inv.expected_yield_t, 'price_per_kg': inv.price_per_kg,
        'projected_revenue': inv.expected_revenue, 'net_profit': inv.net_profit, 'roi_percent': inv.roi_percent,
        'payback_years': inv.payback_years, 'recommendation': inv.recommendation or text, 'level': level,
        'suitability_class': suitability_class, 'created_at': _iso(inv.created_at),
        'rule': f'Rule of thumb: invest if ROI is at least {INVEST_MIN_ROI:g}% and payback is within '
                f'{INVEST_MAX_PAYBACK_YEARS:g} years.',
        'disclaimer': ('Indicative only. Costs, yields and prices are benchmark estimates in UGX, not a loan '
                       'appraisal. Confirm with local extension and current market prices.'),
    }


@api_bp.route('/plots/<int:plot_id>/investment', methods=['GET'])
def get_investment(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    rows = (InvestmentScenario.query.filter_by(plot_id=plot.id)
            .order_by(InvestmentScenario.created_at.desc(), InvestmentScenario.id.desc()).limit(20).all())
    classes = {a.id: a.suitability_class for a in Assessment.query.filter_by(plot_id=plot.id).all()}
    return jsonify({'success': True, 'investments': [_investment_json(r, classes.get(r.assessment_id)) for r in rows]})


@api_bp.route('/plots/<int:plot_id>/investment', methods=['POST'])
def calculate_plot_investment(plot_id):
    """Stage 8: estimate cost, revenue, ROI and payback for a crop that has been assessed (stage 6)."""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if data.get('currency') not in (None, '', CURRENCY):
        return json_error(400, 'invalid', f'Figures are benchmark estimates in {CURRENCY}; other currencies are not supported.')
    if not plot.area_ha or plot.area_ha <= 0:
        return json_error(400, 'invalid', 'Parcel has no area.')
    q = Assessment.query.filter_by(plot_id=plot.id)
    if data.get('crop'):
        crop = validate_crop(data.get('crop'), CROP_REQUIREMENTS)
        if not crop:
            return json_error(400, 'invalid', 'Unknown crop.')
        q = q.filter_by(crop=crop)
    assessment = q.order_by(Assessment.created_at.desc(), Assessment.id.desc()).first()
    if assessment is None:
        return json_error(422, 'assessment_required',
                          'Run the suitability assessment first' + (f' for {crop}.' if data.get('crop') else '.'))

    fin = calculate_investment(assessment.crop, plot.area_ha, assessment.suitability_class, CURRENCY)
    text, _level = recommendation(fin['roi_percent'], fin['payback_years'], assessment.suitability_class)
    inv = InvestmentScenario(
        plot_id=plot.id, assessment_id=assessment.id, crop=assessment.crop, currency=CURRENCY,
        land_prep_cost=fin['land_prep'], inputs_cost=fin['inputs'], labour_cost=fin['labour'],
        equipment_cost=fin['equipment'], total_investment=fin['total_investment'],
        expected_yield_t=fin['expected_yield_t'], price_per_kg=fin['price_per_kg'],
        expected_revenue=fin['projected_revenue'], net_profit=fin['net_profit'], roi_percent=fin['roi_percent'],
        payback_years=fin['payback_years'], recommendation=text)
    db.session.add(inv)
    db.session.commit()
    log_action(current_user.id, 'investment', f'plot={plot.id} crop={inv.crop} roi={inv.roi_percent}')
    return jsonify({'success': True, 'investment': _investment_json(inv, assessment.suitability_class),
                    'next_step': 'passport'})


@api_bp.route('/plots/<int:plot_id>/workflow')
def plot_workflow(plot_id):
    """The nine steps in order, with their status for this parcel."""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    return jsonify({'success': True, **workflowsvc.compute(plot)})


@api_bp.route('/plots/<int:plot_id>/passport')
def passport(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot_id)
    assessment = (Assessment.query.filter_by(plot_id=plot_id)
                  .order_by(Assessment.created_at.desc(), Assessment.id.desc()).first())
    inv = (InvestmentScenario.query.filter_by(plot_id=plot_id)
           .order_by(InvestmentScenario.created_at.desc(), InvestmentScenario.id.desc()).first())
    flow = workflowsvc.compute(plot)
    return jsonify({
        'passport_id': f'ALP-{plot.id:05d}',
        'parcel_code': plot.parcel_code, 'assessment_ref': plot.assessment_ref,
        'system': 'AGRILAND – Land Investment Decision Support',
        'generated_at': utcnow().isoformat() + 'Z',
        'disclaimer': 'Decision-support summary with indicative figures. Not a legal title or loan appraisal.',
        'plot': {'name': plot.name, 'owner': plot.owner_name, 'country': plot.country,
                 'region': plot.region, 'subregion': plot.subregion, 'parish': plot.parish, 'village': plot.village,
                 'area_ha': plot.area_ha, 'area_acres': plot.area_acres, 'perimeter_m': plot.perimeter_m},
        'soil': {k: getattr(soil, k) for k in
                 ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'texture',
                  'drainage', 'source', 'quality_status')} if soil else None,
        'climate': climatesvc.climate_json(climatesvc.get_row(plot.id)),
        'assessment': {
            'crop': assessment.crop, 'suitability_class': assessment.suitability_class,
            'score': assessment.score, 'recommendations': assessment.recommendations, 'method': assessment.method,
        } if assessment else None,
        'investment': _investment_json(inv, assessment.suitability_class if assessment else None) if inv else None,
        'workflow': {'completed': flow['completed'], 'total': flow['total'],
                     'stages': [{'number': r['number'], 'label': r['label'], 'status': r['status']} for r in flow['stages']]},
    })


@api_bp.route('/plots/<int:plot_id>/passport.pdf')
def passport_pdf(plot_id):
    from app.models.enterprise import EnterprisePlan
    from app.services.report_service import build_passport_pdf
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot_id)
    assessment = (Assessment.query.filter_by(plot_id=plot_id)
                  .order_by(Assessment.created_at.desc()).first())
    enterprise = (EnterprisePlan.query.filter_by(plot_id=plot_id)
                  .order_by(EnterprisePlan.created_at.desc()).first())
    inv = (InvestmentScenario.query.filter_by(plot_id=plot_id)
           .order_by(InvestmentScenario.created_at.desc(), InvestmentScenario.id.desc()).first())
    buf = build_passport_pdf(plot, soil, assessment, enterprise, climatesvc.get_row(plot.id), inv,
                             workflowsvc.compute(plot))
    return send_file(buf, mimetype='application/pdf', as_attachment=True,
                     download_name=f'AGRILAND_Passport_{plot_id}.pdf')


@api_bp.route('/reports')
def reports():
    ids = owned_plot_ids()
    if not ids:
        return jsonify({'success': True, 'reports': []})
    rows = (Assessment.query.filter(Assessment.plot_id.in_(ids))
            .order_by(Assessment.created_at.desc()).limit(30).all())
    names = {p.id: p.name for p in Plot.query.filter(Plot.id.in_(ids)).all()}
    latest_inv = {}
    for inv in (InvestmentScenario.query.filter(InvestmentScenario.plot_id.in_(ids))
                .order_by(InvestmentScenario.created_at.asc(), InvestmentScenario.id.asc()).all()):
        latest_inv[(inv.plot_id, inv.crop)] = inv
    return jsonify({'success': True, 'reports': [{
        'assessment_id': a.id, 'plot_id': a.plot_id, 'plot_name': names.get(a.plot_id),
        'crop': a.crop, 'suitability_class': a.suitability_class, 'score': a.score,
        'roi_percent': latest_inv[(a.plot_id, a.crop)].roi_percent if (a.plot_id, a.crop) in latest_inv else None,
        'recommendation': latest_inv[(a.plot_id, a.crop)].recommendation if (a.plot_id, a.crop) in latest_inv else None,
        'created_at': _iso(a.created_at),
    } for a in rows]})


@api_bp.route('/alerts')
def alerts():
    from app.services.alerts import build_alerts
    return jsonify({'success': True, 'alerts': build_alerts(current_user)})


# ---------------------------------------------------------------- sampling & climate

@api_bp.route('/plots/<int:plot_id>/sampling-points', methods=['GET'])
def get_sampling_points(plot_id):
    from app.models.sampling import SamplingPoint
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    rows = SamplingPoint.query.filter_by(plot_id=plot.id).order_by(SamplingPoint.id).all()
    counts = dict(db.session.query(SoilReading.sampling_point_id, db.func.count(SoilReading.id))
                  .filter(SoilReading.plot_id == plot.id, SoilReading.sampling_point_id.isnot(None))
                  .group_by(SoilReading.sampling_point_id).all())
    return jsonify({'success': True, 'points': [
        {'id': p.id, 'point_code': p.point_code, 'lat': p.lat, 'lng': p.lng,
         'note': p.note, 'status': p.status, 'readings': counts.get(p.id, 0)} for p in rows]})


@api_bp.route('/plots/<int:plot_id>/sampling-points/plan', methods=['POST'])
def plan_sampling_points(plot_id):
    from app.models.sampling import SamplingPoint
    from app.services.sampling_planner import plan_from_geojson, plan_points_from_bbox
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    count, perr = parse_float(data.get('count', 5), 'count', 1, 12)
    if perr:
        return json_error(400, 'invalid', perr)
    count = int(count or 5)

    geom = json.loads(plot.geometry) if plot.geometry else None
    planned = plan_from_geojson(geom, count) if geom else []
    if not planned and plot.center_lat is not None and plot.center_lng is not None:
        planned = plan_points_from_bbox(plot.center_lat, plot.center_lng, plot.area_ha or 1, count)
    SamplingPoint.query.filter_by(plot_id=plot.id).delete()
    for code, lat, lng in planned:
        db.session.add(SamplingPoint(plot_id=plot.id, point_code=code, lat=lat, lng=lng, status='Planned'))
    db.session.commit()
    log_action(current_user.id, 'plan_sampling', f'plot={plot.id} count={len(planned)}')
    rows = SamplingPoint.query.filter_by(plot_id=plot.id).all()
    return jsonify({'success': True, 'points': [
        {'id': p.id, 'point_code': p.point_code, 'lat': p.lat, 'lng': p.lng, 'status': p.status}
        for p in rows]})


@api_bp.route('/plots/<int:plot_id>/climate', methods=['GET', 'POST'])
def plot_climate(plot_id):
    """GET: the parcel's climate and where it came from. POST: values typed in by the user."""
    from app.models.sampling import ClimateData
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    row = climatesvc.get_row(plot.id)
    if request.method == 'GET':
        return jsonify({'success': True, 'climate': climatesvc.climate_json(row)})

    data = request.get_json(silent=True) or {}
    provided = {}
    for key, label, lo, hi in (('avg_annual_rainfall_mm', 'rainfall', 0, 12000), ('avg_temp_c', 'temperature', -10, 50)):
        if data.get(key) not in (None, ''):
            val, perr = parse_float(data.get(key), label, lo, hi)
            if perr:
                return json_error(400, 'invalid', perr)
            provided[key] = val
    if not provided:
        return json_error(400, 'invalid', 'Enter the annual rainfall and/or the average temperature.')

    if row is None:
        row = ClimateData(plot_id=plot.id, source=climatesvc.SOURCE_NONE)
        db.session.add(row)
    was_power = row.source in (climatesvc.SOURCE_POWER, climatesvc.SOURCE_MIXED)
    for key, val in provided.items():
        setattr(row, key, val)
    # values derived from the dataset no longer describe what the user typed
    if 'avg_annual_rainfall_mm' in provided:
        row.rainy_season_months = row.dry_season_months = None
    if 'avg_temp_c' in provided:
        row.avg_min_temp_c = row.avg_max_temp_c = None
    both = len(provided) == 2
    keeps_dataset_value = was_power and not both and (
        ('avg_annual_rainfall_mm' not in provided and row.avg_annual_rainfall_mm is not None) or
        ('avg_temp_c' not in provided and row.avg_temp_c is not None))
    row.source = climatesvc.SOURCE_MIXED if keeps_dataset_value else climatesvc.SOURCE_ENTERED
    db.session.commit()
    return jsonify({'success': True, 'climate': climatesvc.climate_json(row)})


@api_bp.route('/plots/<int:plot_id>/climate/auto', methods=['POST'])
def plot_climate_auto(plot_id):
    """Fill the climate from the parcel's location. Values typed in by the user are kept unless the
    request says overwrite=true (the app asks the user first)."""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    ok, wait = limiter.hit(f'climate:{current_user.id}', 20, 3600)
    if not ok:
        return too_many(wait)
    overwrite = bool((request.get_json(silent=True) or {}).get('overwrite'))
    status, row, message = climatesvc.autofill_climate(plot, overwrite=overwrite)
    body = {'success': status == 'filled', 'status': status, 'message': message,
            'climate': climatesvc.climate_json(row)}
    code = {'filled': 200, 'kept_entered': 409, 'unavailable': 503, 'disabled': 503}[status]
    body['error'] = None if status == 'filled' else {'kept_entered': 'entered_by_user'}.get(status, 'climate_unavailable')
    return jsonify(body), code


# ---------------------------------------------------------------- devices

ONLINE_WINDOW_SECONDS = 300


def _device_json(d, new_key=None):
    state = calsvc.device_state(d)
    armed = db.session.get(SamplingPoint, d.active_point_id) if d.active_point_id else None
    online = bool(d.last_seen and (utcnow() - d.last_seen).total_seconds() < ONLINE_WINDOW_SECONDS)
    out = {
        'id': d.id, 'device_code': d.device_code, 'label': d.label, 'status': d.status,
        'calibration_state': state['state'], 'calibration_ok': state['ok'], 'days_left': state['days_left'],
        'valid_until': _iso(state['valid_until']), 'has_key': bool(d.api_key_hash), 'key_prefix': d.key_prefix,
        'online': online, 'last_seen': _iso(d.last_seen), 'firmware_version': d.firmware_version,
        'armed_point': armed.point_code if armed else None,
        'armed_at': _iso(d.armed_at) if armed else None,
        # kept for older screens
        'calibration_status': state['state'],
    }
    if new_key:
        out['api_key'] = new_key          # shown exactly once
    return out


def _own_device(device_id):
    d = db.session.get(Device, device_id)
    if d is None or (d.owner_id != current_user.id and not current_user.is_admin):
        return None
    return d


@api_bp.route('/devices', methods=['GET', 'POST'])
def devices():
    if request.method == 'GET':
        q = Device.query if current_user.is_admin else Device.query.filter_by(owner_id=current_user.id)
        return jsonify({'success': True, 'server_url': request.host_url.rstrip('/'),
                        'devices': [_device_json(d) for d in q.order_by(Device.registered_at.desc()).all()]})

    data = request.get_json(silent=True) or {}
    code = clean_text(data.get('device_code'), 50).upper()
    if not code or not all(c.isalnum() or c in '-_' for c in code) or len(code) < 3:
        return json_error(400, 'invalid', 'Device code must be 3+ letters, digits, - or _.')
    ok, wait = limiter.hit(f'dev:{current_user.id}', 20, 3600)
    if not ok:
        return too_many(wait)
    existing = Device.query.filter_by(device_code=code).first()
    if existing:
        if existing.owner_id == current_user.id:
            return jsonify({'success': True, 'id': existing.id, 'already_yours': True,
                            'device': _device_json(existing)})
        return json_error(409, 'device_taken', 'This device is registered to another account.')
    key, key_hash, prefix = generate_device_key()
    dev = Device(device_code=code, label=clean_text(data.get('label'), 120, 'SoilScan Mini'),
                 owner_id=current_user.id, calibration_status='Not calibrated',
                 api_key_hash=key_hash, key_prefix=prefix)
    db.session.add(dev)
    db.session.commit()
    return jsonify({'success': True, 'id': dev.id, 'device': _device_json(dev, new_key=key),
                    'server_url': request.host_url.rstrip('/')})


@api_bp.route('/devices/<int:device_id>/rotate-key', methods=['POST'])
def rotate_device_key(device_id):
    dev = _own_device(device_id)
    if dev is None:
        return json_error(404, 'not_found', 'Device not found.')
    key, key_hash, prefix = generate_device_key()
    dev.api_key_hash, dev.key_prefix = key_hash, prefix
    dev.active_point_id = dev.armed_at = dev.armed_lat = dev.armed_lng = dev.armed_accuracy_m = None
    db.session.commit()
    log_action(current_user.id, 'device_key_rotated', f'device={dev.device_code}')
    return jsonify({'success': True, 'device': _device_json(dev, new_key=key)})


@api_bp.route('/devices/<int:device_id>/arm', methods=['POST'])
def arm_device(device_id):
    """The phone says: the next reading from this SoilScan belongs to this sampling point."""
    dev = _own_device(device_id)
    if dev is None:
        return json_error(404, 'not_found', 'Device not found.')
    if not dev.api_key_hash:
        return json_error(400, 'no_key', 'This device has no key yet. Rotate its key first.')
    if dev.status != 'Active':
        return json_error(400, 'disabled', 'This device is disabled.')
    data = request.get_json(silent=True) or {}
    point = get_owned_point(data.get('point_id'))
    if point is None:
        return json_error(404, 'not_found', 'Sampling point not found.')
    lat, e1 = parse_float(data.get('gps_lat'), 'gps_lat', -90, 90)
    lng, e2 = parse_float(data.get('gps_lng'), 'gps_lng', -180, 180)
    acc, e3 = parse_float(data.get('gps_accuracy_m'), 'gps_accuracy_m', 0, 100000)
    if e1 or e2 or e3:
        return json_error(400, 'invalid', e1 or e2 or e3)
    dev.active_point_id, dev.armed_at = point.id, utcnow()
    dev.armed_lat, dev.armed_lng, dev.armed_accuracy_m = (lat, lng, acc) if valid_fix(lat, lng) else (None, None, None)
    db.session.commit()
    return jsonify({'success': True, 'device': _device_json(dev),
                    'expires_minutes': current_app.config['ARM_TTL_MINUTES'],
                    'message': f'Ready: press the button on the SoilScan to send the reading for {point.point_code}.'})


@api_bp.route('/devices/<int:device_id>/disarm', methods=['POST'])
def disarm_device(device_id):
    dev = _own_device(device_id)
    if dev is None:
        return json_error(404, 'not_found', 'Device not found.')
    dev.active_point_id = dev.armed_at = dev.armed_lat = dev.armed_lng = dev.armed_accuracy_m = None
    db.session.commit()
    return jsonify({'success': True, 'device': _device_json(dev)})


# ---------------------------------------------------------------- enterprise

def _enterprise_json(row):
    return {
        'id': row.id, 'enterprise_type': row.enterprise_type,
        'enterprise_name': row.enterprise_name, 'production_system': row.production_system,
        'input_requirements': row.input_requirements,
        'labour_requirements': row.labour_requirements,
        'infrastructure_requirements': row.infrastructure_requirements,
        'feasibility_score': row.feasibility_score, 'notes': row.notes,
        'assessment_id': row.assessment_id, 'created_at': _iso(row.created_at),
    }


@api_bp.route('/plots/<int:plot_id>/enterprise', methods=['GET'])
def get_enterprise(plot_id):
    from app.models.enterprise import EnterprisePlan
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    row = (EnterprisePlan.query.filter_by(plot_id=plot.id)
           .order_by(EnterprisePlan.created_at.desc()).first())
    return jsonify({'success': True, 'enterprise': _enterprise_json(row) if row else None})


@api_bp.route('/plots/<int:plot_id>/enterprise', methods=['POST'])
def save_enterprise(plot_id):
    from app.models.enterprise import EnterprisePlan
    from app.services.enterprise_engine import build_plan
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    assessment = (Assessment.query.filter_by(plot_id=plot.id)
                  .order_by(Assessment.created_at.desc()).first())
    if not assessment:
        return json_error(422, 'insufficient_data', 'Run a suitability assessment before planning an enterprise.')

    plan = build_plan(
        enterprise_type=clean_text(data.get('enterprise_type'), 60, 'Crop Production'),
        enterprise_name=clean_text(data.get('enterprise_name'), 120) or None,
        production_system=clean_text(data.get('production_system'), 60, 'Commercial Rainfed'),
        suitability_class=assessment.suitability_class, crop=assessment.crop)
    for key in ('input_requirements', 'labour_requirements', 'infrastructure_requirements', 'notes'):
        if data.get(key):
            plan[key] = clean_text(data[key], 1000)
    if data.get('feasibility_score') is not None:
        score, serr = parse_float(data['feasibility_score'], 'feasibility_score', 0, 100)
        if serr:
            return json_error(400, 'invalid', serr)
        if score is not None:
            plan['feasibility_score'] = score

    row = EnterprisePlan(
        plot_id=plot.id, assessment_id=assessment.id,
        enterprise_type=plan['enterprise_type'], enterprise_name=plan['enterprise_name'],
        production_system=plan['production_system'],
        input_requirements=plan['input_requirements'],
        labour_requirements=plan['labour_requirements'],
        infrastructure_requirements=plan['infrastructure_requirements'],
        feasibility_score=plan['feasibility_score'], notes=plan['notes'])
    db.session.add(row)
    db.session.commit()
    log_action(current_user.id, 'enterprise_plan', f'plot={plot.id} type={row.enterprise_type}')
    return jsonify({'success': True, 'enterprise_id': row.id, 'enterprise': _enterprise_json(row)})


# ---------------------------------------------------------------- SPORA AI

def _enrich_spora_context(client_context, plot_id):
    """Everything SPORA may know about this farmer's parcel, built only from data the user owns."""
    context = {}
    crop = validate_crop((client_context or {}).get('crop'), CROP_REQUIREMENTS)
    if crop:
        context['crop'] = crop
    devs = Device.query.filter_by(owner_id=current_user.id).order_by(Device.registered_at.desc()).limit(10).all()
    if devs:
        states = [(d, calsvc.device_state(d)) for d in devs]
        context['devices'] = [{'code': d.device_code, 'state': st['state'], 'ok': st['ok']} for d, st in states]
    if not plot_id:
        return context
    try:
        plot, err = get_owned_plot(int(plot_id))
    except (TypeError, ValueError):
        return context
    if err:
        return context

    context['plot'] = {'id': plot.id, 'name': plot.name, 'area_ha': plot.area_ha, 'region': plot.region,
                       'country': plot.country, 'parcel_code': plot.parcel_code}
    soil = latest_usable_soil(plot.id)
    if soil:
        context['soil'] = {k: getattr(soil, k, None) for k in
                           ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'organic_matter',
                            'organic_carbon', 'temperature_c', 'ec_ds_m', 'soil_depth_cm', 'texture', 'drainage',
                            'quality_status', 'readings_used', 'readings_validated', 'points_used',
                            'points_planned', 'source')}
    context['climate'] = climatesvc.climate_json(climatesvc.get_row(plot.id))

    rows = Assessment.query.filter_by(plot_id=plot.id).order_by(Assessment.created_at.desc(), Assessment.id.desc()).all()
    seen, assessed = set(), []
    for a in rows:
        if a.crop not in seen:
            seen.add(a.crop)
            assessed.append({'crop': a.crop, 'suitability_class': a.suitability_class, 'score': a.score})
    context['assessments'] = assessed
    if rows:
        latest = rows[0]
        try:
            quals = json.loads(latest.limiting_qualities or '{}')
        except ValueError:
            quals = {}
        context['assessment'] = {
            'crop': latest.crop, 'suitability_class': latest.suitability_class, 'score': latest.score,
            'recommendations': latest.recommendations,
            'qualities': [{'name': n, 'rating': d.get('rating'), 'note': d.get('note'), 'limiting': bool(d.get('limiting'))}
                          for n, d in quals.items() if isinstance(d, dict)] if isinstance(quals, dict) else [],
        }
        context['crop'] = context.get('crop') or latest.crop
    inv = (InvestmentScenario.query.filter_by(plot_id=plot.id)
           .order_by(InvestmentScenario.created_at.desc(), InvestmentScenario.id.desc()).first())
    if inv:
        context['investment'] = _investment_json(inv, next((a['suitability_class'] for a in assessed if a['crop'] == inv.crop), None))
    from app.models.enterprise import EnterprisePlan
    ent = (EnterprisePlan.query.filter_by(plot_id=plot.id).order_by(EnterprisePlan.created_at.desc()).first())
    if ent:
        context['enterprise'] = _enterprise_json(ent)
    flow = workflowsvc.compute(plot)
    context['workflow'] = {'completed': flow['completed'], 'total': flow['total'], 'next': flow['next'],
                           'stages': [{k: r[k] for k in ('number', 'key', 'label', 'status', 'detail')} for r in flow['stages']]}
    return context


def _owned_plot_id_or_none(raw):
    try:
        plot, err = get_owned_plot(int(raw))
    except (TypeError, ValueError):
        return None
    return None if err else plot.id


@api_bp.route('/spora/chats', methods=['GET'])
def spora_list_chats():
    from app.models.chat import ChatSession
    rows = (ChatSession.query.filter_by(user_id=current_user.id)
            .order_by(ChatSession.updated_at.desc()).limit(50).all())
    return jsonify({'success': True, 'chats': [{
        'id': c.id, 'title': c.title, 'is_temporary': c.is_temporary,
        'plot_id': c.plot_id, 'updated_at': _iso(c.updated_at)} for c in rows]})


@api_bp.route('/spora/chats', methods=['POST'])
def spora_new_chat():
    from app.models.chat import ChatSession
    data = request.get_json(silent=True) or {}
    is_temp = bool(data.get('temporary') or data.get('is_temporary'))
    session = ChatSession(
        user_id=current_user.id,
        title='Temporary chat' if is_temp else clean_text(data.get('title'), 160, 'New chat'),
        is_temporary=is_temp, plot_id=_owned_plot_id_or_none(data.get('plot_id')),
        updated_at=utcnow())
    db.session.add(session)
    db.session.commit()
    return jsonify({'success': True, 'chat': {
        'id': session.id, 'title': session.title, 'is_temporary': session.is_temporary}})


@api_bp.route('/spora/chats/<int:chat_id>', methods=['GET'])
def spora_get_chat(chat_id):
    from app.models.chat import ChatSession
    session = ChatSession.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    return jsonify({'success': True, 'chat': {
        'id': session.id, 'title': session.title, 'is_temporary': session.is_temporary,
        'messages': [{'id': m.id, 'role': m.role, 'content': m.content,
                      'created_at': _iso(m.created_at)} for m in session.messages]}})


@api_bp.route('/spora/chats/<int:chat_id>', methods=['DELETE'])
def spora_delete_chat(chat_id):
    from app.models.chat import ChatSession
    session = ChatSession.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    db.session.delete(session)
    db.session.commit()
    return jsonify({'success': True})


@api_bp.route('/spora', methods=['POST'])
def spora_chat():
    from app.models.chat import ChatMessage, ChatSession
    from app.services.spora_ai import answer

    ok, wait = limiter.hit(f'spora:{current_user.id}', current_app.config['SPORA_LIMIT'], 60)
    if not ok:
        return too_many(wait)
    data = request.get_json(silent=True) or {}
    message = clean_text(data.get('message') or data.get('text'), SPORA_MAX_CHARS)
    if not message:
        return json_error(400, 'invalid', 'Type a question for SPORA.')

    plot_id = _owned_plot_id_or_none(data.get('plot_id') or (data.get('context') or {}).get('plot_id'))
    is_temp = bool(data.get('temporary') or data.get('is_temporary'))

    session = None
    if data.get('chat_id'):
        try:
            session = ChatSession.query.filter_by(id=int(data['chat_id']), user_id=current_user.id).first()
        except (TypeError, ValueError):
            session = None
    if not session:
        session = ChatSession(
            user_id=current_user.id, title=(message[:48] + '…') if len(message) > 48 else message,
            is_temporary=is_temp, plot_id=plot_id, updated_at=utcnow())
        db.session.add(session)
        db.session.flush()

    # the last few messages let SPORA understand follow-ups such as "and for cassava?"
    recent = (ChatMessage.query.filter_by(session_id=session.id).order_by(ChatMessage.id.desc()).limit(8).all())
    history = [{'role': m.role, 'content': (m.content or '')[:300], 'intent': m.intent} for m in reversed(recent)]

    context = _enrich_spora_context(data.get('context') if isinstance(data.get('context'), dict) else {}, plot_id)
    context['history'] = history
    result = answer(message, context)
    reply = result.get('reply') or ''

    db.session.add(ChatMessage(session_id=session.id, role='user', content=message))
    bot = ChatMessage(session_id=session.id, role='assistant', content=reply, intent=result.get('intent'))
    db.session.add(bot)
    if session.title in ('New chat', 'Temporary chat'):
        session.title = (message[:48] + '…') if len(message) > 48 else message
    session.updated_at = utcnow()
    db.session.commit()
    return jsonify({
        'success': True, 'reply': reply, 'suggestions': result.get('suggestions') or [],
        'source': result.get('source') or 'SPORA farm knowledge', 'web_sources': [],
        'intent': result.get('intent'), 'message_id': bot.id,
        'chat_id': session.id, 'is_temporary': session.is_temporary})


@api_bp.route('/spora/messages/<int:message_id>/feedback', methods=['POST'])
def spora_feedback(message_id):
    """Thumbs up / down on one of SPORA's own answers (1, -1, or 0 to clear)."""
    from app.models.chat import ChatMessage, ChatSession
    msg = (ChatMessage.query.join(ChatSession, ChatSession.id == ChatMessage.session_id)
           .filter(ChatMessage.id == message_id, ChatMessage.role == 'assistant',
                   ChatSession.user_id == current_user.id).first())
    if msg is None:
        return json_error(404, 'not_found', 'Message not found.')
    value = (request.get_json(silent=True) or {}).get('value')
    if value not in (1, -1, 0):
        return json_error(400, 'invalid', 'value must be 1, -1 or 0.')
    msg.feedback = value or None
    db.session.commit()
    return jsonify({'success': True, 'feedback': msg.feedback})
