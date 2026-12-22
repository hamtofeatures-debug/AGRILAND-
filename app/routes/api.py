import json
import os
from urllib.parse import urlparse

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_login import current_user

from app import db
from app.models import Assessment, Plot, SoilReading
from app.models.sampling import Device, SamplingPoint
from app.security import (CURRENCIES, admin_required, clean_text, csrf_guard,
                          generate_device_key, get_owned_plot, get_owned_point, json_error, latest_usable_soil, limiter,
                          missing_soil_inputs, owned_plot_ids, parse_float, plots_query_for_user,
                          too_many, validate_crop, validate_currency, validate_geojson_polygon,
                          validate_soil_payload)
from app.services.area_calculator import calculate_polygon_metrics
from app.services.audit import log_action
from app.services import calibration as calsvc
from app.services import climate as climatesvc
from app.services.financial_engine import calculate_investment
from app.services.geo_utils import gps_assessment, valid_fix
from app.services.verification import auto_verify
from app.services.suitability_engine import (CROP_REQUIREMENTS, attach_config_meta,
                                             evaluate_suitability, plain_limiting_message)
from app.utils import parse_client_time, utcnow

api_bp = Blueprint('api', __name__)

SPORA_MAX_CHARS = 2000


def _public_app_url():
    configured = current_app.config.get('APP_BASE_URL')
    parsed = urlparse(configured or request.url_root)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        parsed = urlparse(request.url_root)
    return parsed._replace(path=parsed.path.rstrip('/') + '/', params='', query='', fragment='').geturl()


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


def _photo_plot(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return None, err
    if plot.user_id is None or plot.user_id != current_user.id:
        return None, json_error(404, 'not_found', 'Parcel not found.')
    return plot, None


def _report_number(plot):
    return f'ALP-{plot.id:05d}'


def _current_users_photo(plot):
    if plot.user_id is None or plot.user_id != current_user.id:
        return None
    from app.models import ParcelPhoto
    return ParcelPhoto.query.filter_by(plot_id=plot.id).first()


def _owner_write_plot(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return None, err
    if plot.user_id is None or plot.user_id != current_user.id:
        return None, json_error(404, 'not_found', 'Parcel not found.')
    return plot, None


def _latest_regional_row(plot_id):
    from app.models import RegionalCheck
    return (RegionalCheck.query.filter_by(plot_id=plot_id)
            .order_by(RegionalCheck.created_at.desc(), RegionalCheck.id.desc()).first())


def _latest_assessment(plot_id, raw_id=None):
    query = Assessment.query.filter_by(plot_id=plot_id)
    if raw_id not in (None, ''):
        try:
            query = query.filter_by(id=int(raw_id))
        except (TypeError, ValueError):
            return None
    return query.order_by(Assessment.created_at.desc(), Assessment.id.desc()).first()


def _regional_payload(plot_id):
    from app.services.regional_check import regional_check_json
    return regional_check_json(_latest_regional_row(plot_id))


def _recommendation_payload(assessment, plot):
    if assessment is None or plot.user_id is None:
        return None
    from app.services.recommendations import latest_recommendation, recommendation_json
    return recommendation_json(latest_recommendation(assessment.id, plot.user_id))


@api_bp.route('/config')
def app_config():
    return jsonify({
        'default_lat': current_app.config['DEFAULT_LAT'],
        'default_lng': current_app.config['DEFAULT_LNG'],
        'default_zoom': current_app.config['DEFAULT_ZOOM'],
        'region_name': current_app.config['DEFAULT_REGION_NAME'],
        'app_name': current_app.config['APP_NAME'],
        'app_url': _public_app_url(),
        'google_client_id': current_app.config.get('GOOGLE_CLIENT_ID') or '',
    })


# ---------------------------------------------------------------- plots

@api_bp.route('/plots', methods=['GET'])
def list_plots():
    plots = (plots_query_for_user()
             .order_by(Plot.created_at.desc()).limit(100).all())
    return jsonify([{
        'id': p.id, 'name': p.name, 'owner_name': p.owner_name,
        'country': p.country, 'region': p.region, 'subregion': p.subregion,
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
        purpose=clean_text(data.get('purpose'), 120, 'Agricultural investment'),
        geometry=json.dumps(geom),
        center_lat=sum(lats) / len(lats),
        center_lng=sum(lngs) / len(lngs),
        area_ha=metrics['hectares'], area_acres=metrics['acres'], perimeter_m=metrics['perimeter'],
    )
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
        'geometry': json.loads(plot.geometry) if plot.geometry else None,
        'area_ha': plot.area_ha, 'area_acres': plot.area_acres, 'perimeter_m': plot.perimeter_m,
        'center_lat': plot.center_lat, 'center_lng': plot.center_lng,
        'soil': {
            'ph': soil.ph, 'nitrogen': soil.nitrogen, 'phosphorus': soil.phosphorus,
            'potassium': soil.potassium, 'moisture': soil.moisture,
            'organic_matter': soil.organic_matter, 'texture': soil.texture,
            'soil_depth_cm': soil.soil_depth_cm, 'drainage': soil.drainage, 'source': soil.source,
            'quality_status': soil.quality_status, 'readings_used': soil.readings_used,
            'readings_validated': soil.readings_validated, 'points_used': soil.points_used,
            'points_planned': soil.points_planned,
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
    plot, err = _owner_write_plot(plot_id)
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
        if device and device.owner_id != current_user.id:
            device = None            # someone else's device: do not link it
    mode = cleaned['measurement_mode']
    if mode in ('Direct Probe', 'Prepared Solution') and not device:
        return json_error(400, 'device_required',
                          'Link a registered SoilScan device (Scanner tab) to save a probe reading, '
                          'or choose Manual entry.')

    dstate = calsvc.device_state(device) if device else None

    # A reading the phone relayed from a connected SoilScan (Bluetooth / USB) carries the calibration token
    # the device reported. The server checks it against a certified, unexpired calibration; a device that
    # fails the check has its readings refused. Without a token the old rule applies: typed or relayed
    # readings are used but never verified.
    token = clean_text((body or {}).get('calibration_token'), 16).lower()
    relayed = bool(token and device and cleaned['connection_source'] in ('Bluetooth', 'USB')
                   and mode in ('Direct Probe', 'Prepared Solution'))
    relay_cal = None
    if relayed:
        cal_ok, reason, relay_cal = calsvc.check_device_token(device, token)
        if not cal_ok:
            return json_error(422, 'device_not_calibrated', reason)

    geo = (gps_assessment(point, cleaned.get('gps_lat'), cleaned.get('gps_lng'), cleaned.get('gps_accuracy_m'))
           if point else {'distance_m': None, 'notes': [], 'downgrade': False, 'no_point': True})
    via_api = bool(relayed and current_app.config.get('SOILSCAN_RELAY_VERIFY', True))
    outcome = auto_verify(cleaned, via_device_api=via_api,
                          calibrated=bool(relayed or (dstate and dstate['ok'])), geo=geo)
    if relayed and outcome['verified']:
        outcome['notes'] += f' Relayed from the SoilScan over {cleaned["connection_source"]} by the phone.'

    client_ts = parse_client_time((body or {}).get('client_recorded_at'))
    reading = SoilReading(
        plot_id=plot.id, sampling_point_id=point.id if point else None, **cleaned,
        device_id=device.device_code if device else None,
        calibration_status=dstate['state'] if dstate else None,
        calibration_id=(relay_cal.id if relay_cal else (dstate['calibration'].id if dstate and dstate['ok'] else None)),
        quality_status=outcome['status'], verification_notes=outcome['notes'],
        distance_to_point_m=geo['distance_m'],
        source=f'{mode} (device {device.device_code})' if device else mode,
        is_lab_verified=False,
        **({'recorded_at': client_ts} if client_ts else {}),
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
    plot, err = _owner_write_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    crop = validate_crop(data.get('crop'), CROP_REQUIREMENTS)
    if not crop:
        return json_error(400, 'invalid', 'Unknown crop.')
    currency = validate_currency(data.get('currency'))
    if not currency:
        return json_error(400, 'invalid', 'Unsupported currency. Use one of: ' + ', '.join(sorted(CURRENCIES)))
    if not plot.area_ha or plot.area_ha <= 0:
        return json_error(400, 'invalid', 'Parcel has no area.')

    soil = latest_usable_soil(plot_id)
    missing = missing_soil_inputs(soil)
    if missing:
        return json_error(422, 'insufficient_data',
                          'Not enough soil data for an assessment. Missing: ' + ', '.join(missing) + '.')

    climate = climatesvc.ensure_climate(plot)     # tries the parcel location once if rainfall is still unknown
    suit = attach_config_meta(evaluate_suitability(crop, soil, climate))
    finance = calculate_investment(crop, plot.area_ha, suit['suitability_class'], currency)

    assessment = Assessment(
        plot_id=plot_id, crop=crop,
        suitability_class=suit['suitability_class'], score=suit['score'],
        limiting_qualities=json.dumps(suit.get('qualities')),
        recommendations=suit.get('recommendations'), currency=currency,
        total_investment=finance.get('total_investment'),
        projected_revenue=finance.get('projected_revenue'),
        net_profit=finance.get('net_profit'), roi_percent=finance.get('roi_percent'),
        payback_years=finance.get('payback_years'),
        report_json=json.dumps({'suitability': suit, 'finance': finance}),
        method=suit.get('method'),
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
                                'parcel. If you know your local rainfall, enter it in the climate card.')
    suit['points_used'] = soil.points_used
    suit['points_planned'] = soil.points_planned
    if suit.get('unreviewed_ranges'):
        suit['range_note'] = ('Rainfall / depth ranges for this crop are general values that have not been '
                              'reviewed yet. Check them with an extension officer.')
    suit['regional_check'] = _regional_payload(plot.id)

    finance = dict(finance)
    finance['currency'] = currency
    finance['currency_note'] = f'Amounts in {currency} (set at assessment).'
    finance['disclaimer'] = ('Indicative only. Costs, yields and ROI are benchmark estimates, '
                             'not a loan appraisal. Confirm with local extension and current market prices.')
    if suit['suitability_class'] == 'N' or (finance.get('roi_percent') or 0) < 0:
        finance['warning'] = 'Not recommended on current soil data: improve the land or choose another crop.'
    return jsonify({'success': True, 'assessment_id': assessment.id,
                    'suitability': suit, 'finance': finance,
                    'regional_check': suit['regional_check'],
                    'recommendation': _recommendation_payload(assessment, plot)})


def _recent_assessments(plot_id, limit=20):
    query = Assessment.query.filter_by(plot_id=plot_id).order_by(
        Assessment.created_at.desc(), Assessment.id.desc())
    if limit is not None:
        query = query.limit(limit)
    return query.all()


@api_bp.route('/plots/<int:plot_id>/assessments', methods=['GET'])
def list_assessments(plot_id):
    """Assessment history of one parcel, newest first, with the suitability factors and the cost
    breakdown that were stored when each one was run (used by the Results, Investment and Passport screens)."""
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    rows = _recent_assessments(plot.id)
    regional = _regional_payload(plot.id)
    out = []
    for a in rows:
        try:
            report = json.loads(a.report_json or '{}')
        except ValueError:
            report = {}
        suit = report.get('suitability') or {}
        fin = report.get('finance') or {}
        out.append({
            'id': a.id, 'crop': a.crop, 'suitability_class': a.suitability_class, 'score': a.score,
            'qualities': suit.get('qualities') or {}, 'most_limiting': suit.get('most_limiting'),
            'limiting_plain': plain_limiting_message(suit.get('most_limiting'), a.suitability_class)
            if suit.get('most_limiting') else '',
            'coverage': suit.get('coverage'), 'missing_factors': suit.get('missing_factors') or [],
            'recommendations': a.recommendations, 'method': a.method,
            'regional_check': regional, 'recommendation': _recommendation_payload(a, plot),
            'currency': a.currency, 'finance': {
                'land_prep': fin.get('land_prep'), 'inputs': fin.get('inputs'),
                'labour': fin.get('labour'), 'equipment': fin.get('equipment'),
                'total_investment': a.total_investment, 'projected_revenue': a.projected_revenue,
                'net_profit': a.net_profit, 'roi_percent': a.roi_percent, 'payback_years': a.payback_years,
                'expected_yield_t': fin.get('expected_yield_t'), 'price_per_kg': fin.get('price_per_kg'),
            },
            'created_at': _iso(a.created_at),
        })
    return jsonify({'success': True, 'assessments': out})


@api_bp.route('/plots/<int:plot_id>/regional-check', methods=['GET'])
def get_regional_check(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    return jsonify({'success': True, 'regional_check': _regional_payload(plot.id)})


@api_bp.route('/plots/<int:plot_id>/regional-check', methods=['POST'])
def run_regional_check(plot_id):
    from app.models import RegionalCheck
    from app.services import regional_check as regional_service

    plot, err = _owner_write_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot.id)
    if soil is None:
        return json_error(422, 'insufficient_data', 'Add a soil profile before running the regional cross-check.')
    ok, wait = limiter.hit(f'regional_check:{current_user.id}', current_app.config.get('REGIONAL_CHECK_PER_MINUTE', 10), 60)
    if not ok:
        return too_many(wait)
    assessment = _latest_assessment(plot.id)
    result = regional_service.cross_check(plot, soil)
    row = RegionalCheck(
        plot_id=plot.id, assessment_id=assessment.id if assessment else None,
        status=result['status'], verdict=result['verdict'], source=result['source'],
        result_json=json.dumps(result),
    )
    db.session.add(row)
    db.session.commit()
    log_action(current_user.id, 'regional_check', f'plot={plot.id} verdict={row.verdict}')
    return jsonify({'success': True, 'regional_check': regional_service.regional_check_json(row)})


@api_bp.route('/plots/<int:plot_id>/recommendations', methods=['GET'])
def get_recommendations(plot_id):
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    assessment = _latest_assessment(plot.id, request.args.get('assessment_id'))
    return jsonify({'success': True, 'recommendation': _recommendation_payload(assessment, plot)})


@api_bp.route('/plots/<int:plot_id>/recommendations', methods=['POST'])
def create_recommendations(plot_id):
    from app.models import AIRecommendation
    from app.services import spora_llm
    from app.services.recommendations import (ai_prompt, built_in_recommendations,
                                               build_recommendation_context, latest_recommendation,
                                               recommendation_json)

    plot, err = _owner_write_plot(plot_id)
    if err:
        return err
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        data = {}
    assessment = _latest_assessment(plot.id, data.get('assessment_id'))
    if assessment is None:
        return json_error(422, 'insufficient_data', 'Run a crop assessment before requesting recommendations.')
    refresh = data.get('refresh') is True
    if not refresh:
        cached = latest_recommendation(assessment.id, current_user.id)
        if cached:
            return jsonify({'success': True, 'recommendation': recommendation_json(cached), 'cached': True})

    regional = _regional_payload(plot.id)
    fallback_reason = None
    ai = None
    if spora_llm.is_enabled():
        allowed, fallback_reason = _recommendation_ai_allowed(current_user.id)
        if allowed:
            context = build_recommendation_context(
                plot, latest_usable_soil(plot.id), assessment, regional, climatesvc.get_row(plot.id))
            try:
                ai = spora_llm.generate(ai_prompt(assessment, regional), [], context)
            except Exception as exc:
                current_app.logger.warning('Recommendation AI unavailable: %s', type(exc).__name__)
                fallback_reason = 'unavailable'
        elif fallback_reason == 'minute':
            fallback_reason = 'minute_limit'
        elif fallback_reason == 'daily':
            fallback_reason = 'daily_limit'
    body = clean_text(ai.get('reply'), 6000) if ai else ''
    if body:
        source, provider = 'ai', ai.get('provider')
    else:
        body = built_in_recommendations(assessment, regional)
        source, provider = 'built-in', None
        if fallback_reason is None:
            fallback_reason = 'unavailable'
    row = AIRecommendation(
        plot_id=plot.id, assessment_id=assessment.id, user_id=current_user.id,
        body=body, source=source, provider=provider,
    )
    db.session.add(row)
    db.session.commit()
    log_action(current_user.id, 'recommendations_generated', f'plot={plot.id} assessment={assessment.id} source={source}')
    return jsonify({'success': True, 'recommendation': recommendation_json(row),
                    'cached': False, 'fallback_reason': fallback_reason})


@api_bp.route('/plots/<int:plot_id>/photo', methods=['POST'])
def upload_plot_photo(plot_id):
    from werkzeug.exceptions import RequestEntityTooLarge
    from app.models import ParcelPhoto
    from app.services import parcel_photos, spora_media

    plot, err = _photo_plot(plot_id)
    if err:
        return err
    ok, wait = limiter.hit(f'parcel_photo_up:{current_user.id}', 20, 60)
    if not ok:
        return too_many(wait)
    limit = current_app.config['PARCEL_PHOTO_MAX_BYTES']
    try:
        upload = request.files.get('photo')
    except RequestEntityTooLarge:
        return json_error(413, 'too_large', f'That photo is too big. Choose one up to {limit // 1048576} MB.')
    if upload is None:
        return json_error(400, 'invalid', 'Choose a parcel photo to upload.')
    head = upload.stream.read(16)
    kind, mime = spora_media.detect(head)
    if kind != 'image' or mime not in parcel_photos.IMAGE_MIME_TYPES:
        return json_error(415, 'unsupported', parcel_photos.UNSUPPORTED_PHOTO)
    upload.stream.seek(0)
    data = upload.stream.read(limit + 1)
    if len(data) > limit:
        return json_error(413, 'too_large', f'That photo is too big. Choose one up to {limit // 1048576} MB.')
    if not data or not parcel_photos.valid_image(data):
        return json_error(415, 'unsupported', parcel_photos.UNSUPPORTED_PHOTO)

    previous = ParcelPhoto.query.filter_by(plot_id=plot.id).first()
    previous_path = parcel_photos.path_for(previous) if previous else None
    stored_name = parcel_photos.store(data, mime)
    try:
        if previous:
            db.session.delete(previous)
            db.session.flush()
        photo = ParcelPhoto(plot_id=plot.id, stored_name=stored_name, mime=mime, size_bytes=len(data))
        db.session.add(photo)
        db.session.commit()
    except Exception:
        db.session.rollback()
        parcel_photos.remove_path(os.path.join(current_app.config['PARCEL_PHOTO_UPLOAD_DIR'], stored_name))
        raise
    if previous_path:
        parcel_photos.remove_path(previous_path)
    log_action(current_user.id, 'parcel_photo_uploaded', f'plot={plot.id}')
    return jsonify({'success': True, 'photo': parcel_photos.photo_json(photo)})


@api_bp.route('/plots/<int:plot_id>/photo', methods=['GET'])
def get_plot_photo(plot_id):
    from app.models import ParcelPhoto
    from app.services import parcel_photos

    plot, err = _photo_plot(plot_id)
    if err:
        return err
    photo = ParcelPhoto.query.filter_by(plot_id=plot.id).first()
    if photo is None:
        return json_error(404, 'not_found', 'No parcel photo has been uploaded.')
    try:
        response = send_file(parcel_photos.path_for(photo), mimetype=photo.mime, conditional=True, max_age=0)
    except FileNotFoundError:
        return json_error(404, 'not_found', 'The parcel photo file is missing.')
    response.headers['Cache-Control'] = 'private, no-cache'
    response.headers['Content-Disposition'] = 'inline'
    return response


@api_bp.route('/plots/<int:plot_id>/photo', methods=['DELETE'])
def delete_plot_photo(plot_id):
    from app.models import ParcelPhoto
    from app.services import parcel_photos

    plot, err = _photo_plot(plot_id)
    if err:
        return err
    photo = ParcelPhoto.query.filter_by(plot_id=plot.id).first()
    if photo is None:
        return json_error(404, 'not_found', 'No parcel photo has been uploaded.')
    path = parcel_photos.path_for(photo)
    db.session.delete(photo)
    db.session.commit()
    parcel_photos.remove_path(path)
    log_action(current_user.id, 'parcel_photo_deleted', f'plot={plot.id}')
    return jsonify({'success': True})


@api_bp.route('/plots/<int:plot_id>', methods=['DELETE'])
def delete_plot(plot_id):
    """Delete a parcel and everything that belongs to it. Only the owner can do this (an administrator may
    read other farmers' parcels but never deletes them)."""
    from app.models.chat import ChatSession
    from app.models.enterprise import EnterprisePlan
    from app.models.sampling import ClimateData
    from app.models import AIRecommendation, ParcelPhoto, RegionalCheck
    from app.services import parcel_photos

    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    if plot.user_id is None or plot.user_id != current_user.id:
        return json_error(403, 'forbidden', 'Only the owner can delete this parcel.')

    photo = ParcelPhoto.query.filter_by(plot_id=plot.id).first()
    photo_path = parcel_photos.path_for(photo) if photo else None
    if photo:
        db.session.delete(photo)
        db.session.flush()

    regional_count = RegionalCheck.query.filter_by(plot_id=plot.id).delete(synchronize_session=False)
    recommendation_count = AIRecommendation.query.filter_by(plot_id=plot.id).delete(synchronize_session=False)

    # Children first (readings point at sampling points), then the parcel itself.
    removed = {
        'readings': SoilReading.query.filter_by(plot_id=plot.id).delete(synchronize_session=False),
        'assessments': Assessment.query.filter_by(plot_id=plot.id).delete(synchronize_session=False),
        'enterprise_plans': EnterprisePlan.query.filter_by(plot_id=plot.id).delete(synchronize_session=False),
        'climate': ClimateData.query.filter_by(plot_id=plot.id).delete(synchronize_session=False),
        'sampling_points': SamplingPoint.query.filter_by(plot_id=plot.id).delete(synchronize_session=False),
        'photos': 1 if photo else 0,
        'regional_checks': regional_count,
        'recommendations': recommendation_count,
    }
    # SPORA chats stay, they just stop pointing at a parcel that no longer exists.
    ChatSession.query.filter_by(plot_id=plot.id).update({'plot_id': None}, synchronize_session=False)
    pid = plot.id
    db.session.delete(plot)
    db.session.commit()
    if photo_path:
        parcel_photos.remove_path(photo_path)
    log_action(current_user.id, 'plot_deleted', f'plot={pid}')
    return jsonify({'success': True, 'deleted': removed})


@api_bp.route('/plots/<int:plot_id>/passport')
def passport(plot_id):
    from app.services import parcel_photos

    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot_id)
    assessments = _recent_assessments(plot_id, limit=None)
    assessment = assessments[0] if assessments else None
    photo = _current_users_photo(plot)
    regional = _regional_payload(plot.id)
    recommendation = _recommendation_payload(assessment, plot)
    return jsonify({
        'passport_id': _report_number(plot),
        'report_number': _report_number(plot),
        'photo': parcel_photos.photo_json(photo) if photo else None,
        'regional_check': regional,
        'recommendation': recommendation,
        'app_url': _public_app_url(),
        'assessments': [{'id': a.id, 'crop': a.crop, 'suitability_class': a.suitability_class,
                         'score': a.score, 'created_at': _iso(a.created_at)} for a in assessments],
        'system': 'AGRILAND – Land Investment Decision Support',
        'generated_at': utcnow().isoformat() + 'Z',
        'disclaimer': 'Decision-support summary with indicative figures. Not a legal title or loan appraisal.',
        'plot': {'name': plot.name, 'owner': plot.owner_name, 'country': plot.country,
                 'region': plot.region, 'subregion': plot.subregion, 'area_ha': plot.area_ha,
                 'area_acres': plot.area_acres, 'perimeter_m': plot.perimeter_m},
        'soil': {k: getattr(soil, k) for k in
                 ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'texture',
                  'drainage', 'source', 'quality_status')} if soil else None,
        'climate': climatesvc.climate_json(climatesvc.get_row(plot.id)),
        'assessment': {
            'crop': assessment.crop, 'suitability_class': assessment.suitability_class,
            'score': assessment.score, 'recommendations': assessment.recommendations,
            'total_investment': assessment.total_investment,
            'projected_revenue': assessment.projected_revenue,
            'roi_percent': assessment.roi_percent, 'payback_years': assessment.payback_years,
            'method': assessment.method,
            'regional_check': regional, 'recommendation': recommendation,
        } if assessment else None,
    })


@api_bp.route('/plots/<int:plot_id>/passport.pdf')
def passport_pdf(plot_id):
    from app.models.enterprise import EnterprisePlan
    from app.services import parcel_photos
    from app.services.report_service import build_passport_pdf
    plot, err = get_owned_plot(plot_id)
    if err:
        return err
    soil = latest_usable_soil(plot_id)
    assessments = _recent_assessments(plot_id, limit=None)
    assessment = assessments[0] if assessments else None
    enterprise = (EnterprisePlan.query.filter_by(plot_id=plot_id)
                  .order_by(EnterprisePlan.created_at.desc()).first())
    photo = _current_users_photo(plot)
    try:
        photo_bytes = parcel_photos.read_bytes(photo) if photo else None
    except OSError:
        photo_bytes = None
    regional = _regional_payload(plot.id)
    recommendation = _recommendation_payload(assessment, plot)
    buf = build_passport_pdf(plot, soil, assessment, enterprise, climatesvc.get_row(plot.id),
                             app_url=_public_app_url(), assessments=assessments,
                             photo=photo, photo_bytes=photo_bytes,
                             regional_check=regional, recommendation=recommendation)
    return send_file(buf, mimetype='application/pdf', as_attachment=True,
                     download_name=f'AGRILAND_Passport_ALP-{plot.id:05d}.pdf')


@api_bp.route('/reports')
def reports():
    ids = owned_plot_ids()
    if not ids:
        return jsonify({'success': True, 'reports': []})
    rows = (Assessment.query.filter(Assessment.plot_id.in_(ids))
            .order_by(Assessment.created_at.desc()).limit(30).all())
    names = {p.id: p.name for p in Plot.query.filter(Plot.id.in_(ids)).all()}
    return jsonify({'success': True, 'reports': [{
        'assessment_id': a.id, 'plot_id': a.plot_id, 'plot_name': names.get(a.plot_id),
        'crop': a.crop, 'suitability_class': a.suitability_class, 'score': a.score,
        'roi_percent': a.roi_percent, 'created_at': _iso(a.created_at),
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
    plot, err = _owner_write_plot(plot_id)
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
    # Clear foreign key references before deleting sampling points
    from app.models.soil import SoilReading
    SoilReading.query.filter(
        SoilReading.sampling_point_id.in_(
            db.session.query(SamplingPoint.id).filter_by(plot_id=plot.id)
        )
    ).update({'sampling_point_id': None}, synchronize_session=False)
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
    plot, err = _owner_write_plot(plot_id)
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
    plot, err = _owner_write_plot(plot_id)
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
    if d is None or d.owner_id != current_user.id:
        return None
    return d


@api_bp.route('/devices', methods=['GET', 'POST'])
def devices():
    if request.method == 'GET':
        q = Device.query.filter_by(owner_id=current_user.id)
        return jsonify({'success': True, 'server_url': request.host_url.rstrip('/'),
                        'require_calibration': bool(current_app.config.get('REQUIRE_CALIBRATION', True)),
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


@api_bp.route('/devices/link-check', methods=['POST'])
def device_link_check():
    """Right after a SoilScan is connected by Bluetooth or USB: is this serial registered to this farmer, and does the
    calibration token it reports match a certified, unexpired calibration?"""
    data = request.get_json(silent=True) or {}
    code = clean_text(data.get('device_code'), 50).upper()
    token = clean_text(data.get('token'), 16).lower()
    if not code:
        return json_error(400, 'invalid', 'The SoilScan did not report its serial number.')
    dev = Device.query.filter_by(device_code=code).first()
    if dev is None:
        return jsonify({'success': True, 'registered': False, 'yours': False,
                        'message': f'{code} is not registered. Register it on the Scan tab first.'})
    if dev.owner_id != current_user.id and not current_user.is_admin:
        return jsonify({'success': True, 'registered': True, 'yours': False,
                        'message': f'{code} is registered to another account.'})
    ok, reason, cal = calsvc.check_device_token(dev, token)
    return jsonify({'success': True, 'registered': True, 'yours': True, 'device': _device_json(dev),
                    'calibration': {'ok': ok, 'reason': '' if ok else reason,
                                    'valid_until': _iso(cal.valid_until) if cal else None},
                    'relay_verification': bool(current_app.config.get('SOILSCAN_RELAY_VERIFY', True))})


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
    plot, err = _owner_write_plot(plot_id)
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
    """Everything SPORA may know about the farmer's work, read only from the farmer's own data:
    parcel, soil (and how far to trust it), climate, sampling progress, suitability, enterprise,
    investment, and which step of the AGRILAND journey comes next."""
    from app.models.enterprise import EnterprisePlan

    context = {}
    crop = validate_crop((client_context or {}).get('crop'), CROP_REQUIREMENTS)
    if crop:
        context['crop'] = crop
    mine = Plot.query.filter_by(user_id=current_user.id)
    context['plots_count'] = mine.count()

    plot = None
    if plot_id:
        try:
            plot, err = get_owned_plot(int(plot_id))
        except (TypeError, ValueError):
            return context
        if err:
            return context
    else:
        # No parcel open: talk about the newest one rather than pretending there is none.
        plot = mine.order_by(Plot.id.desc()).first()
        if plot:
            context['plot_assumed'] = True
    if not plot:
        context['next_step'] = 'map'
        return context

    soil = latest_usable_soil(plot.id)
    assessment = (Assessment.query.filter_by(plot_id=plot.id)
                  .order_by(Assessment.created_at.desc(), Assessment.id.desc()).first())
    enterprise = (EnterprisePlan.query.filter_by(plot_id=plot.id)
                  .order_by(EnterprisePlan.created_at.desc()).first())
    climate = climatesvc.get_row(plot.id)

    context['plot'] = {'id': plot.id, 'name': plot.name, 'area_ha': plot.area_ha, 'subregion': plot.subregion,
                       'region': plot.region, 'country': plot.country}

    planned = SamplingPoint.query.filter_by(plot_id=plot.id).count()
    visited = (db.session.query(SoilReading.sampling_point_id)
               .filter(SoilReading.plot_id == plot.id, SoilReading.sampling_point_id.isnot(None))
               .distinct().count())
    context['sampling'] = {'planned': planned, 'visited': visited}

    if soil:
        context['soil'] = {k: getattr(soil, k) for k in
                           ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'texture', 'drainage',
                            'soil_depth_cm', 'quality_status', 'points_used', 'points_planned', 'readings_used')}
    if climate and climatesvc.has_values(climate):
        context['climate'] = {'rainfall_mm': climate.avg_annual_rainfall_mm, 'temp_c': climate.avg_temp_c}
    if assessment:
        try:
            quals = json.loads(assessment.limiting_qualities or '{}')
        except ValueError:
            quals = {}
        most_lim = next((k for k, v in quals.items() if isinstance(v, dict) and v.get('limiting')), None) \
            if isinstance(quals, dict) else None
        context['assessment'] = {
            'crop': assessment.crop, 'suitability_class': assessment.suitability_class,
            'score': assessment.score, 'recommendations': assessment.recommendations,
            'most_limiting': most_lim,
            'limiting_plain': plain_limiting_message(most_lim, assessment.suitability_class) if most_lim else ''}
        context['crop'] = assessment.crop
        if assessment.total_investment is not None:
            context['finance'] = {
                'currency': assessment.currency or 'UGX', 'total_investment': assessment.total_investment,
                'projected_revenue': assessment.projected_revenue, 'net_profit': assessment.net_profit,
                'roi_percent': assessment.roi_percent, 'payback_years': assessment.payback_years}
    if enterprise:
        context['enterprise'] = {'name': enterprise.enterprise_name, 'type': enterprise.enterprise_type,
                                 'system': enterprise.production_system, 'feasibility': enterprise.feasibility_score}

    # The journey, in the Master Package order
    if not soil:
        step = 'soil' if planned else 'sampling'
    elif not assessment:
        step = 'assess'
    elif not enterprise:
        step = 'enterprise'
    elif 'finance' not in context:
        step = 'investment'
    else:
        step = 'passport'
    context['next_step'] = step
    return context


def _owned_plot_id_or_none(raw):
    try:
        plot, err = get_owned_plot(int(raw))
    except (TypeError, ValueError):
        return None
    return None if err else plot.id


def _purge_empty_chats(user_id):
    """A chat only exists once a message was sent. Remove any empty ones left behind (older versions
    saved a chat as soon as SPORA was opened)."""
    from app.models.chat import ChatMessage, ChatSession
    has_messages = db.session.query(ChatMessage.session_id).filter(ChatMessage.session_id == ChatSession.id).exists()
    empty = ChatSession.query.filter(ChatSession.user_id == user_id, ~has_messages).all()
    for chat in empty:
        db.session.delete(chat)
    if empty:
        db.session.commit()


@api_bp.route('/spora/chats', methods=['GET'])
def spora_list_chats():
    from app.models.chat import ChatSession
    _purge_empty_chats(current_user.id)
    rows = (ChatSession.query.filter_by(user_id=current_user.id)
            .order_by(ChatSession.updated_at.desc()).limit(50).all())
    return jsonify({'success': True, 'chats': [{
        'id': c.id, 'title': c.title, 'is_temporary': c.is_temporary,
        'plot_id': c.plot_id, 'updated_at': _iso(c.updated_at)} for c in rows]})


@api_bp.route('/spora/chats', methods=['POST'])
def spora_new_chat():
    """Starting a chat saves nothing: the chat is created by the first message (POST /api/spora).
    Kept so that an older cached app screen does not break."""
    data = request.get_json(silent=True) or {}
    return jsonify({'success': True, 'saved': False, 'chat': None,
                    'is_temporary': bool(data.get('temporary') or data.get('is_temporary'))})


@api_bp.route('/spora/chats', methods=['DELETE'])
def spora_delete_all_chats():
    """Delete every chat of the signed-in farmer, with the photos and videos attached to them."""
    from app.models.chat import ChatSession
    from app.services import spora_media
    chats = ChatSession.query.filter_by(user_id=current_user.id).all()
    for chat in chats:
        spora_media.purge_session_files(chat)
        db.session.delete(chat)
    db.session.commit()
    return jsonify({'success': True, 'deleted': len(chats)})


@api_bp.route('/spora/chats/<int:chat_id>', methods=['GET'])
def spora_get_chat(chat_id):
    from app.models.chat import ChatSession
    from app.services import spora_media
    session = ChatSession.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    return jsonify({'success': True, 'chat': {
        'id': session.id, 'title': session.title, 'is_temporary': session.is_temporary,
        'messages': [{'id': m.id, 'role': m.role, 'content': m.content,
                      'attachments': [spora_media.attachment_json(a) for a in m.attachments],
                      'created_at': _iso(m.created_at)} for m in session.messages]}})


@api_bp.route('/spora/chats/<int:chat_id>', methods=['DELETE'])
def spora_delete_chat(chat_id):
    from app.models.chat import ChatSession
    from app.services import spora_media
    session = ChatSession.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    spora_media.purge_session_files(session)
    db.session.delete(session)
    db.session.commit()
    return jsonify({'success': True})


@api_bp.route('/spora/status')
def spora_status():
    """Tells the app whether an AI service is behind SPORA, so it can show an honest privacy note."""
    from app.services import spora_llm
    st = spora_llm.status()
    note = ''
    if st['enabled']:
        note = ('Answers come from an AI service (' + ' / '.join(st['providers']) + '). Your question, a short summary '
                'of your farm data (without your name or the parcel location on the map) and any photo you attach are '
                'sent to it. Do not share anything private.')
    return jsonify({'success': True, 'ai': {'enabled': st['enabled'], 'vision': st['vision'], 'note': note}})


@api_bp.route('/spora/attachments', methods=['POST'])
def spora_upload():
    """Receive one photo or video. It stays unsent (message_id empty) until a message is sent with it."""
    from werkzeug.exceptions import RequestEntityTooLarge
    from app.models.chat import SporaAttachment
    from app.services import spora_media

    cfg = current_app.config
    # The API-wide body limit is 1 MB; AgrilandRequest lets this one route take a photo or a short video.
    ok, wait = limiter.hit(f'spora_up:{current_user.id}', 20, 60)
    if not ok:
        return too_many(wait)
    try:
        upload = request.files.get('file')
    except RequestEntityTooLarge:
        return json_error(413, 'too_large', 'That file is too big. Photos can be up to '
                          f'{cfg["SPORA_MAX_IMAGE_BYTES"] // 1048576} MB and videos up to {cfg["SPORA_MAX_VIDEO_BYTES"] // 1048576} MB.')
    if upload is None:
        return json_error(400, 'invalid', 'Choose a photo or a video to attach.')

    head = upload.stream.read(16)
    kind, mime = spora_media.detect(head)
    if not kind:
        return json_error(415, 'unsupported', mime)
    limit = cfg['SPORA_MAX_IMAGE_BYTES'] if kind == 'image' else cfg['SPORA_MAX_VIDEO_BYTES']

    spora_media.purge_stale_unsent(current_user.id)
    stored = SporaAttachment.query.filter_by(user_id=current_user.id).count()
    pending = SporaAttachment.query.filter_by(user_id=current_user.id, message_id=None).count()
    if stored >= cfg['SPORA_MAX_STORED_ATTACHMENTS']:
        return json_error(409, 'quota', 'You have reached the limit of saved photos and videos. Delete old chats to free space.')
    if pending >= cfg['SPORA_MAX_ATTACHMENTS'] * 2:
        return json_error(409, 'quota', 'Too many unsent attachments. Send your message or remove some first.')

    name = spora_media.new_stored_name(mime)
    folder = spora_media._user_dir(current_user.id)
    path = os.path.join(folder, name)
    size = len(head)
    try:
        with open(path, 'wb') as out:
            out.write(head)
            while True:
                chunk = upload.stream.read(1024 * 256)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError('too big')
                out.write(chunk)
    except ValueError:
        os.remove(path)
        return json_error(413, 'too_large', f'That {kind} is too big (limit {limit // 1048576} MB). '
                          + ('Record a shorter clip.' if kind == 'video' else 'Choose a smaller photo.'))
    except OSError:
        if os.path.exists(path):
            os.remove(path)
        return json_error(500, 'server_error', 'Could not save the file. Try again.')

    att = SporaAttachment(user_id=current_user.id, kind=kind, mime=mime, size_bytes=size, stored_name=name)
    db.session.add(att)
    db.session.commit()
    return jsonify({'success': True, 'attachment': spora_media.attachment_json(att)}), 201


@api_bp.route('/spora/attachments/<int:att_id>', methods=['DELETE'])
def spora_remove_upload(att_id):
    """Remove an attachment that has not been sent yet (sent ones go away with their chat)."""
    from app.models.chat import SporaAttachment
    from app.services import spora_media
    att = SporaAttachment.query.filter_by(id=att_id, user_id=current_user.id).first_or_404()
    if att.message_id is not None:
        return json_error(409, 'already_sent', 'This file was already sent. Delete the chat to remove it.')
    spora_media.remove_file(att)
    db.session.delete(att)
    db.session.commit()
    return jsonify({'success': True})


def _recommendation_ai_allowed(user_id):
    from app.services.recommendations import ai_daily_count
    cfg = current_app.config
    if ai_daily_count(user_id) >= cfg.get('RECOMMENDATION_AI_DAILY_LIMIT', 20):
        return False, 'daily'
    ok, _wait = limiter.hit(f'recommendation_ai:{user_id}', cfg.get('RECOMMENDATION_AI_PER_MINUTE', 5), 60)
    if not ok:
        return False, 'minute'
    return True, None


def _ai_allowed(user_id):
    """Per-minute and per-day caps on AI answers for one farmer (the built-in answers are never capped here)."""
    from datetime import datetime, timezone
    from app.models.chat import ChatMessage, ChatSession
    cfg = current_app.config
    ok, _wait = limiter.hit(f'spora_ai:{user_id}', cfg['SPORA_AI_PER_MINUTE'], 60)
    if not ok:
        return False
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    used = (ChatMessage.query.join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .filter(ChatSession.user_id == user_id, ChatMessage.role == 'assistant',
                    ChatMessage.provider.isnot(None), ChatMessage.created_at >= start).count())
    return used < cfg['SPORA_AI_DAILY_LIMIT']


def _load_images(atts):
    """The farmer's attached photos as (bytes, mime) for the vision model."""
    from app.services import spora_llm, spora_media
    out = []
    for att in atts:
        if att.kind != 'image' or len(out) >= spora_llm.MAX_IMAGES:
            continue
        try:
            path = spora_media.path_for(att)
            if os.path.getsize(path) > spora_llm.MAX_IMAGE_BYTES:
                continue
            with open(path, 'rb') as fh:
                out.append((fh.read(), att.mime))
        except OSError:
            continue
    return out


def _chat_title(message, atts):
    if message:
        return (message[:48] + '…') if len(message) > 48 else message
    kinds = {a.kind for a in atts}
    return 'Photo' if kinds == {'image'} else ('Video' if kinds == {'video'} else 'Photo and video')


@api_bp.route('/spora', methods=['POST'])
def spora_chat():
    from app.models.chat import ChatMessage, ChatSession, SporaAttachment
    from app.services import spora_llm, spora_media
    from app.services.spora_ai import answer

    ok, wait = limiter.hit(f'spora:{current_user.id}', current_app.config['SPORA_LIMIT'], 60)
    if not ok:
        return too_many(wait)
    data = request.get_json(silent=True) or {}
    message = clean_text(data.get('message') or data.get('text'), SPORA_MAX_CHARS)

    raw_ids = data.get('attachment_ids') or []
    if not isinstance(raw_ids, list) or len(raw_ids) > current_app.config['SPORA_MAX_ATTACHMENTS']:
        return json_error(400, 'invalid', f'You can attach up to {current_app.config["SPORA_MAX_ATTACHMENTS"]} files.')
    try:
        ids = {int(i) for i in raw_ids}
    except (TypeError, ValueError):
        return json_error(400, 'invalid', 'Bad attachment.')
    atts = (SporaAttachment.query.filter(SporaAttachment.id.in_(ids), SporaAttachment.user_id == current_user.id,
                                         SporaAttachment.message_id.is_(None)).all() if ids else [])
    if len(atts) != len(ids):
        return json_error(400, 'invalid', 'One of the attachments is no longer available. Attach it again.')
    if not message and not atts:
        return json_error(400, 'invalid', 'Type a question for SPORA.')

    plot_id = _owned_plot_id_or_none(data.get('plot_id') or (data.get('context') or {}).get('plot_id'))
    context = _enrich_spora_context(data.get('context') if isinstance(data.get('context'), dict) else {}, plot_id)
    is_temp = bool(data.get('temporary') or data.get('is_temporary'))

    session = None
    if data.get('chat_id'):
        try:
            session = ChatSession.query.filter_by(id=int(data['chat_id']), user_id=current_user.id).first()
        except (TypeError, ValueError):
            session = None
    if not session:
        session = ChatSession(
            user_id=current_user.id, title=_chat_title(message, atts),
            is_temporary=is_temp, plot_id=plot_id, updated_at=utcnow())
        db.session.add(session)
        db.session.flush()

    # What was said before in this chat (the AI sees the last few turns; photos appear as a marker)
    history = [{'role': m.role, 'content': (m.content or '') + (' [photo/video attached]' if m.attachments else '')}
               for m in list(session.messages)[-spora_llm.MAX_HISTORY:]]

    user_msg = ChatMessage(session_id=session.id, role='user', content=message)
    db.session.add(user_msg)
    db.session.flush()
    for att in atts:
        att.message_id = user_msg.id

    base = answer(message or 'what is my next step', context)         # built-in knowledge + the action buttons
    ai, ai_off_reason = None, None
    if spora_llm.is_enabled():
        if not _ai_allowed(current_user.id):
            ai_off_reason = 'limit'
        else:
            images = _load_images(atts) if spora_llm.gemini_ready() else []
            try:
                ai = spora_llm.generate(message or spora_llm.DEFAULT_PHOTO_PROMPT, history, context, images)
            except spora_llm.AIUnavailable:
                ai_off_reason = 'unavailable'

    provider = None
    if ai:
        provider = ai['provider']
        reply = ai['reply']
        notes = []
        if any(a.kind == 'video' for a in atts):
            notes.append('I cannot watch videos yet, so tell me what the video shows.')
        if any(a.kind == 'image' for a in atts) and not ai['images_used']:
            notes.append('I could not look at your photo this time, so this answer uses your words only.')
        if notes:
            reply += '\n\n' + ' '.join(notes)
        result = {'reply': reply, 'actions': base.get('actions') or [],
                  'source': 'Spora AI · ' + {'gemini': 'Gemini', 'groq': 'Groq', 'mistral': 'Mistral AI'}.get(provider, provider),
                  'suggestions': (['What is my next step?', 'What limits my farm?', 'How do I improve my soil?']
                                  if context.get('plot') else ['How do I start?', 'What is S1 S2 S3?', 'How do I improve my land?'])}
    else:
        if atts and not message:
            # No AI available to look at the picture: say so plainly instead of pretending.
            result = {'reply': (f'I received your {spora_media.describe(atts)} and saved it in this chat. '
                                'I cannot look inside photos or videos right now, so please tell me what you see '
                                '(for example the crop, the leaf colour, spots, insects or the state of the soil) '
                                'and I will advise you.'),
                      'suggestions': [], 'source': 'SPORA', 'actions': base.get('actions') or []}
        else:
            result = dict(base)
            if atts:
                result['reply'] = ((result.get('reply') or '') +
                                   f'\n\nI saved your {spora_media.describe(atts)} in this chat. I cannot look inside '
                                   'photos or videos right now, so this answer is based on your words only.')
        if ai_off_reason:
            result['source'] = ('Built-in farm knowledge (daily AI limit reached)' if ai_off_reason == 'limit'
                                else 'Built-in farm knowledge (the AI service is not available right now)')
    reply = result.get('reply') or ''
    db.session.add(ChatMessage(session_id=session.id, role='assistant', content=reply, provider=provider))
    if session.title in ('New chat', 'Temporary chat'):
        session.title = _chat_title(message, atts)
    session.updated_at = utcnow()
    db.session.commit()
    return jsonify({
        'success': True, 'reply': reply, 'suggestions': result.get('suggestions') or [],
        'source': result.get('source') or 'SPORA farm knowledge',
        'web_sources': result.get('web_sources') or [], 'actions': result.get('actions') or [],
        'chat_id': session.id, 'is_temporary': session.is_temporary})
