"""SoilScan device API (Wi-Fi). Authenticated by a per-device key, not by a user session.

  POST /api/v1/soilscan/ping   - "is my key valid?"
  POST /api/v1/soilscan/sync   - upload one reading to the sampling point the phone armed

The request/response format is the one the SoilScan firmware already uses.
"""
from flask import Blueprint, current_app, jsonify, request

from app import db
from app.models.sampling import Device, SamplingPoint
from app.models.soil import SoilReading
from app.models.user import User
from app.security import hash_device_key, limiter, validate_soil_payload
from app.services.calibration import check_device_token
from app.services.geo_utils import gps_assessment
from app.services.verification import auto_verify
from app.utils import utcnow
from datetime import timedelta

device_api_bp = Blueprint('device_api', __name__)

# firmware field -> app field
FIELD_MAP = {'ph': 'ph', 'ec_ds_m': 'ec_ds_m', 'moisture_pct': 'moisture', 'temperature_c': 'temperature_c',
             'nitrate_n_ppm': 'nitrogen', 'phosphorus_ppm': 'phosphorus', 'potassium_ppm': 'potassium'}


def _err(status, message, code=None):
    body = {'status': 'error', 'success': False, 'message': message}
    if code:
        body['code'] = code
    return jsonify(body), status


def _authenticate():
    """X-Device-Key: agl_...  (or Authorization: Bearer agl_...)."""
    key = request.headers.get('X-Device-Key')
    if not key:
        auth = request.headers.get('Authorization', '')
        if auth.lower().startswith('bearer '):
            key = auth[7:].strip()
    if not key or len(key) > 200:
        return None, _err(401, 'Missing device key.')
    dev = Device.query.filter_by(api_key_hash=hash_device_key(key)).first()
    if dev is None:
        limiter.hit('devkey-miss:' + (request.remote_addr or '?'), 30, 300)   # slow down key guessing
        return None, _err(401, 'Invalid device key.')
    cfg = current_app.config
    ok, wait = limiter.hit(f'dev:{dev.id}', cfg['DEVICE_RATE_LIMIT'], 60)
    if not ok:
        return None, _err(429, 'Too many uploads. Wait a moment.', 'rate_limited')
    if dev.status != 'Active':
        return None, _err(403, 'This device is disabled.')
    owner = db.session.get(User, dev.owner_id) if dev.owner_id else None
    if owner is None or not owner.is_active:
        return None, _err(403, 'The device owner account is not active.')
    dev.last_seen = utcnow()
    dev.last_ip = request.remote_addr
    return (dev, owner), None


def _armed_point(dev):
    """The sampling point the phone armed, unless the arming has expired."""
    if not dev.active_point_id or not dev.armed_at:
        return None
    ttl = timedelta(minutes=current_app.config['ARM_TTL_MINUTES'])
    if utcnow() - dev.armed_at > ttl:
        return None
    point = db.session.get(SamplingPoint, dev.active_point_id)
    if point is None or point.plot.user_id != dev.owner_id:      # parcel no longer belongs to the owner
        return None
    return point


@device_api_bp.route('/ping', methods=['GET', 'POST'])
def ping():
    auth, err = _authenticate()
    if err:
        return err
    dev, _owner = auth
    db.session.commit()
    return jsonify({'status': 'ok', 'success': True, 'device': dev.label or dev.device_code,
                    'armed': _armed_point(dev) is not None})


@device_api_bp.route('/sync', methods=['POST'])
def sync_measurement():
    auth, err = _authenticate()
    if err:
        return err
    dev, owner = auth
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err(400, 'Send a JSON body.')

    # 1. only calibrated devices may upload
    cal_ok, cal_why, cal_row = check_device_token(dev, data.get('cal_token'))
    if not cal_ok and current_app.config['REQUIRE_CALIBRATION']:
        db.session.commit()                                             # keep last_seen
        return _err(403, cal_why, 'not_calibrated')

    # 2. which sampling point? only the one the phone armed
    point = _armed_point(dev)
    if point is None:
        db.session.commit()
        return _err(409, 'No sampling point is armed. In the AGRILAND app open Soil, choose a point and tap '
                         '"Connect SoilScan", then take the reading.', 'not_armed')

    # 3. values (firmware names -> app names), validated like any other reading
    mapped = {FIELD_MAP[k]: data.get(k) for k in FIELD_MAP if k in data}
    if all(v in (None, '') for v in mapped.values()):
        return _err(400, 'The upload contains no measurement values.')
    ok, cleaned = validate_soil_payload({**mapped, 'measurement_mode': data.get('measurement_mode') or 'Direct Probe',
                                         'connection_source': 'Wi-Fi'})
    if not ok:
        return _err(400, cleaned)
    if cleaned['measurement_mode'] not in ('Direct Probe', 'Prepared Solution'):
        return _err(400, 'Devices may only upload Direct Probe or Prepared Solution readings.')
    cleaned.pop('device_id', None)

    # 4. verification: the phone's GPS fix from the moment the device was armed
    geo = gps_assessment(point, dev.armed_lat, dev.armed_lng, dev.armed_accuracy_m)
    outcome = auto_verify(cleaned, via_device_api=True, calibrated=cal_ok, geo=geo)
    has_fix = geo['distance_m'] is not None

    reading = SoilReading(
        plot_id=point.plot_id, sampling_point_id=point.id, **{k: v for k, v in cleaned.items()
                                                              if k not in ('gps_lat', 'gps_lng', 'gps_accuracy_m')},
        device_id=dev.device_code, calibration_status='Calibrated' if cal_ok else 'Not calibrated',
        calibration_id=cal_row.id if cal_ok and cal_row else None,
        quality_status=outcome['status'], verification_notes=outcome['notes'], is_lab_verified=False,
        source=f'SoilScan {dev.device_code} (Wi-Fi)',
        gps_lat=dev.armed_lat if has_fix else None, gps_lng=dev.armed_lng if has_fix else None,
        gps_accuracy_m=dev.armed_accuracy_m if has_fix else None, distance_to_point_m=geo['distance_m'])
    reading.connection_source = 'Wi-Fi'
    db.session.add(reading)
    if outcome['status'] in ('Validated', 'Provisional'):
        point.status = 'Sampled'

    if data.get('firmware_version'):
        dev.firmware_version = str(data['firmware_version'])[:20]
    dev.active_point_id = None                      # one reading per "Connect SoilScan" tap
    dev.armed_lat = dev.armed_lng = dev.armed_accuracy_m = dev.armed_at = None
    db.session.commit()
    return jsonify({'status': 'success', 'success': True, 'message': 'SoilScan reading saved.',
                    'point_code': point.point_code, 'quality_status': outcome['status'],
                    'verified': outcome['verified'], 'notes': outcome['notes'],
                    'measurement_id': reading.id}), 201
