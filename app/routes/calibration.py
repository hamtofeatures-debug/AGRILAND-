"""Admin calibration of SoilScan devices (certificate workflow)."""
import json

from flask import Blueprint, jsonify, request
from flask_login import current_user

from app import db
from app.models.calibration import SoilScanCalibration, SoilScanCalibrationPoint
from app.models.sampling import Device
from app.models.user import User
from app.security import clean_text, csrf_guard, json_error, parse_float
from app.services import calibration as cal
from app.services.audit import log_action
from app.utils import utcnow

calibration_bp = Blueprint('calibration', __name__)


@calibration_bp.before_request
def _gate():
    if not current_user.is_authenticated:
        return json_error(401, 'login_required', 'Log in as admin.')
    if not current_user.is_admin:
        return json_error(403, 'forbidden', 'Admin access only.')
    return csrf_guard()


def _iso(dt):
    return dt.isoformat() + 'Z' if dt else None


def _calibration_json(c, with_points=True):
    params = cal.loads(c.params, [])
    coeffs = cal.loads(c.coefficients, {})
    out = {
        'id': c.id, 'device_id': c.device_id, 'status': c.status, 'params': params,
        'tolerances': cal.loads(c.tolerances, {}), 'coefficients': coeffs,
        'results': cal.loads(c.results, None), 'token': c.token, 'valid_days': c.valid_days,
        'started_at': _iso(c.started_at), 'applied_at': _iso(c.applied_at),
        'completed_at': _iso(c.completed_at), 'valid_until': _iso(c.valid_until),
        'commands': cal.commands_for(coeffs, c.token) if coeffs and c.token else [],
    }
    if with_points:
        out['points'] = [{'id': p.id, 'parameter': p.parameter, 'stage': p.stage,
                          'reference_value': p.reference_value, 'measured_value': p.measured_value,
                          'standard_label': p.standard_label} for p in c.points]
    return out


def _device_row(d):
    st = cal.device_state(d)
    owner = db.session.get(User, d.owner_id) if d.owner_id else None
    active = st['in_progress']
    return {'id': d.id, 'device_code': d.device_code, 'label': d.label, 'status': d.status,
            'owner_email': owner.email if owner else None, 'state': st['state'], 'ok': st['ok'],
            'valid_until': _iso(st['valid_until']), 'days_left': st['days_left'],
            'in_progress': active.id if active else None}


@calibration_bp.route('/params')
def params():
    return jsonify({'success': True, 'params': {
        k: {'label': v['label'], 'unit': v['unit'], 'default_tol': v['default_tol'], 'presets': v['presets'],
            'min_points': v['min_points'], 'rec_points': v['rec_points'], 'hint': v['hint'],
            'raw': v['raw'], 'cmd': v['cmd']} for k, v in cal.PARAMS.items()},
        'choices': cal.CHOICES, 'default_valid_days': cal.DEFAULT_VALID_DAYS})


@calibration_bp.route('/devices')
def devices():
    rows = Device.query.order_by(Device.registered_at.desc()).all()
    return jsonify({'success': True, 'devices': [_device_row(d) for d in rows]})


@calibration_bp.route('/start', methods=['POST'])
def start():
    data = request.get_json(silent=True) or {}
    try:
        device_id = int(data.get('device_id') or 0)
    except (ValueError, TypeError):
        return json_error(400, 'invalid', 'Invalid device ID.')
    device = db.session.get(Device, device_id)
    if device is None:
        return json_error(404, 'not_found', 'Unknown device.')
    keys = cal.expand_choices(data.get('choices'))
    if not keys:
        return json_error(400, 'invalid', 'Choose at least one measurement to calibrate.')
    if cal.device_state(device)['in_progress']:
        return json_error(409, 'in_progress', 'A calibration is already in progress for this device. Finish or cancel it first.')
    tolerances = {}
    given = data.get('tolerances') if isinstance(data.get('tolerances'), dict) else {}
    for k in keys:
        tol, err = parse_float(given.get(k, cal.PARAMS[k]['default_tol']), 'tolerance', 0.0001, 1000)
        if err or tol is None:
            return json_error(400, 'invalid', err or 'Tolerance required.')
        tolerances[k] = tol
    days, err = parse_float(data.get('valid_days', cal.DEFAULT_VALID_DAYS), 'valid_days', 1, 365)
    if err:
        return json_error(400, 'invalid', err)
    row = SoilScanCalibration(device_id=device.id, params=json.dumps(keys), tolerances=json.dumps(tolerances),
                              valid_days=int(days or cal.DEFAULT_VALID_DAYS), started_by=current_user.id,
                              notes=clean_text(data.get('notes'), 500) or None)
    db.session.add(row)
    db.session.commit()
    log_action(current_user.id, 'calibration_start', f'device={device.device_code} cal={row.id}')
    return jsonify({'success': True, 'calibration': _calibration_json(row)})


def _get(cal_id):
    return db.session.get(SoilScanCalibration, cal_id)


@calibration_bp.route('/<int:cal_id>')
def detail(cal_id):
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    return jsonify({'success': True, 'calibration': _calibration_json(row)})


@calibration_bp.route('/<int:cal_id>/points', methods=['POST'])
def add_point(cal_id):
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    data = request.get_json(silent=True) or {}
    stage = data.get('stage')
    if stage not in ('calibration', 'verification'):
        return json_error(400, 'invalid', 'stage must be calibration or verification.')
    if (stage == 'calibration') != (row.status == 'Calibrating'):
        return json_error(409, 'wrong_step', 'Calibration points are added before the correction is applied; '
                                             'check points after.' if stage == 'calibration' else
                                             'Apply the correction to the device before adding check points.')
    key = data.get('parameter')
    if key not in cal.loads(row.params, []):
        return json_error(400, 'invalid', 'That measurement is not part of this calibration.')
    spec = cal.PARAMS[key]
    ref, e1 = parse_float(data.get('reference_value'), 'reference_value', spec['lo'], spec['hi'])
    meas, e2 = parse_float(data.get('measured_value'), 'measured_value', -1e6, 1e6)
    if e1 or e2 or ref is None or meas is None:
        return json_error(400, 'invalid', e1 or e2 or 'reference_value and measured_value are required.')
    temp, _ = parse_float(data.get('temperature_c'), 'temperature_c', -10, 80)
    point = SoilScanCalibrationPoint(calibration_id=row.id, parameter=key, stage=stage, reference_value=ref,
                                     measured_value=meas, temperature_c=temp,
                                     standard_label=clean_text(data.get('standard_label'), 80) or None)
    db.session.add(point)
    db.session.commit()
    return jsonify({'success': True, 'calibration': _calibration_json(row)})


@calibration_bp.route('/<int:cal_id>/compute', methods=['POST'])
def compute(cal_id):
    """Fit gain/offset from the raw readings of the standards and return the commands for the device."""
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    if row.status != 'Calibrating':
        return json_error(409, 'wrong_step', 'The correction was already applied. Cancel and start again to change it.')
    coeffs = {}
    try:
        for key in cal.loads(row.params, []):
            pts = [p for p in row.points if p.parameter == key and p.stage == 'calibration']
            need = cal.PARAMS[key]['min_points']
            if len(pts) < need:
                raise cal.CalibrationError(f'{cal.PARAMS[key]["label"]}: measure at least {need} standards (have {len(pts)}).')
            coeffs[key] = cal.fit_linear([(p.measured_value, p.reference_value) for p in pts])
    except cal.CalibrationError as exc:
        return json_error(400, 'calibration_failed', str(exc))
    row.coefficients = json.dumps(coeffs)
    row.token = cal.new_token()
    db.session.commit()
    return jsonify({'success': True, 'calibration': _calibration_json(row)})


@calibration_bp.route('/<int:cal_id>/applied', methods=['POST'])
def applied(cal_id):
    """The correction is now in the device: confirm with the device's own CALGET reply."""
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    coeffs = cal.loads(row.coefficients, {})
    if row.status != 'Calibrating' or not coeffs or not row.token:
        return json_error(409, 'wrong_step', 'Compute the correction first.')
    echo = (request.get_json(silent=True) or {}).get('echo')
    if not cal.echo_matches(coeffs, echo, row.token):
        return json_error(400, 'echo_mismatch', 'The device reply does not match the correction that was sent. '
                                                'Send the commands again and paste the CALGET reply.')
    # From this moment the device carries the NEW correction, so any earlier certificate is void.
    (SoilScanCalibration.query.filter(SoilScanCalibration.device_id == row.device_id,
                                      SoilScanCalibration.status == 'Passed')
     .update({'status': 'Superseded'}, synchronize_session=False))
    row.status, row.applied_at = 'Verifying', utcnow()
    db.session.commit()
    return jsonify({'success': True, 'calibration': _calibration_json(row)})


@calibration_bp.route('/<int:cal_id>/finish', methods=['POST'])
def finish(cal_id):
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    if row.status != 'Verifying':
        return json_error(409, 'wrong_step', 'Apply the correction to the device and add check points first.')
    keys = cal.loads(row.params, [])
    by_param = {k: [p for p in row.points if p.parameter == k and p.stage == 'verification'] for k in keys}
    result = cal.evaluate(by_param, cal.loads(row.tolerances, {}), keys)
    now = utcnow()
    row.results = json.dumps(result)
    row.completed_at = now
    device = db.session.get(Device, row.device_id)
    if result['passed']:
        row.status, row.valid_until = 'Passed', cal.valid_until_from(now, row.valid_days)
        device.calibration_status = 'Calibrated'
    else:
        row.status = 'Failed'
        device.calibration_status = 'Not calibrated'
    db.session.commit()
    log_action(current_user.id, 'calibration_finish', f'device={device.device_code} cal={row.id} {row.status}')
    return jsonify({'success': True, 'passed': result['passed'], 'calibration': _calibration_json(row)})


@calibration_bp.route('/<int:cal_id>/cancel', methods=['POST'])
def cancel(cal_id):
    row = _get(cal_id)
    if row is None:
        return json_error(404, 'not_found', 'Unknown calibration.')
    if row.status not in ('Calibrating', 'Verifying'):
        return json_error(409, 'wrong_step', 'This calibration is already finished.')
    row.status, row.completed_at = 'Cancelled', utcnow()
    db.session.commit()
    return jsonify({'success': True})
