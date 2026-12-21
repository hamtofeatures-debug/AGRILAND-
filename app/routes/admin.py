from datetime import timedelta

from flask import Blueprint, jsonify, request
from flask_login import current_user

from app import db
from app.models.sampling import AuditEvent, Device
from app.models.user import User
from app.security import clean_text, csrf_guard, generate_device_key, json_error
from app.services.audit import log_action
from app.utils import utcnow

# The admin panel runs the platform: accounts, SoilScan devices and the audit log.
# It deliberately has nothing about land mapping, soil results, crop suitability or investment figures, and it
# has no way to change anyone's role: who is an administrator is set by the server (ADMIN_EMAIL / ADMIN_EMAILS).
admin_bp = Blueprint('admin', __name__)


@admin_bp.before_request
def _admin_gate():
    """One gate for the whole blueprint: logged in, admin, and CSRF on writes."""
    if not current_user.is_authenticated:
        return json_error(401, 'login_required', 'Log in as admin to open this panel.')
    if not current_user.is_admin:
        return json_error(403, 'forbidden', 'Admin access only.')
    return csrf_guard()


def _iso(dt):
    return dt.isoformat() if dt else None


@admin_bp.route('/summary')
def summary():
    since = utcnow() - timedelta(hours=24)
    return jsonify({'success': True, 'stats': {
        'users': User.query.count(),
        'active_users': User.query.filter(db.or_(User.status.is_(None), User.status != 'Disabled')).count(),
        'disabled_users': User.query.filter_by(status='Disabled').count(),
        'devices': Device.query.count(),
        'calibrated_devices': Device.query.filter_by(calibration_status='Calibrated').count(),
        'events_24h': AuditEvent.query.filter(AuditEvent.created_at >= since).count(),
    }})


@admin_bp.route('/users')
def users():
    rows = User.query.order_by(User.created_at.desc()).limit(200).all()
    return jsonify({'success': True, 'users': [{
        'id': u.id, 'name': u.name, 'email': u.email, 'status': u.status or 'Active',
        'phone': u.phone, 'created_at': _iso(u.created_at),
    } for u in rows]})


@admin_bp.route('/audit')
def audit():
    rows = AuditEvent.query.order_by(AuditEvent.created_at.desc()).limit(100).all()
    return jsonify({'success': True, 'events': [{
        'id': e.id, 'user_id': e.user_id, 'action': e.action, 'detail': e.detail,
        'created_at': _iso(e.created_at),
    } for e in rows]})


def _device_json(d):
    from app.services import calibration as calsvc
    state = calsvc.device_state(d)
    owner = db.session.get(User, d.owner_id) if d.owner_id else None
    return {
        'id': d.id, 'device_code': d.device_code, 'label': d.label, 'owner_id': d.owner_id,
        'owner_name': owner.name if owner else None, 'owner_email': owner.email if owner else None,
        'status': d.status or 'Active', 'calibration_status': d.calibration_status,
        'state': state['state'], 'calibration_ok': state['ok'],
        'valid_until': _iso(state['valid_until']), 'days_left': state['days_left'],
        'in_progress': bool(state['in_progress']),
        'firmware_version': d.firmware_version, 'key_prefix': d.key_prefix,
        'last_seen': _iso(d.last_seen), 'registered_at': _iso(d.registered_at),
    }


@admin_bp.route('/devices', methods=['GET'])
def admin_devices():
    rows = Device.query.order_by(Device.registered_at.desc()).all()
    return jsonify({'success': True, 'devices': [_device_json(d) for d in rows]})


@admin_bp.route('/devices', methods=['POST'])
def register_device():
    data = request.get_json(silent=True) or {}
    code = clean_text(data.get('device_code'), 50).upper()
    if not code or len(code) < 3 or not all(c.isalnum() or c in '-_' for c in code):
        return json_error(400, 'invalid', 'Device code must be 3+ letters, digits, - or _.')
    if Device.query.filter_by(device_code=code).first():
        return json_error(409, 'device_taken', 'This device code is already registered.')
    owner = None
    if data.get('owner_id') not in (None, ''):
        owner = db.session.get(User, data.get('owner_id'))
        if owner is None:
            return json_error(400, 'invalid', 'Unknown owner account.')
    key, key_hash, prefix = generate_device_key()
    dev = Device(device_code=code, label=clean_text(data.get('label'), 120, 'SoilScan Mini'),
                 owner_id=owner.id if owner else None, status='Active',
                 calibration_status='Not calibrated',
                 firmware_version=clean_text(data.get('firmware_version'), 20) or None,
                 api_key_hash=key_hash, key_prefix=prefix)
    db.session.add(dev)
    db.session.commit()
    log_action(current_user.id, 'device_register', f'device={code} owner_id={dev.owner_id}')
    out = _device_json(dev)
    out['api_key'] = key          # the plain key is shown exactly once
    return jsonify({'success': True, 'device': out})


@admin_bp.route('/devices/<int:device_id>/status', methods=['POST'])
def set_device_status(device_id):
    data = request.get_json(silent=True) or {}
    status = str(data.get('status') or '').title()
    if status not in ('Active', 'Retired'):
        return json_error(400, 'invalid', 'Status must be Active or Retired.')
    dev = db.get_or_404(Device, device_id)
    if dev.status != status:
        dev.status = status
        if status == 'Retired':
            dev.active_point_id = dev.armed_at = dev.armed_lat = dev.armed_lng = dev.armed_accuracy_m = None
        db.session.commit()
        log_action(current_user.id, 'device_status', f'device={dev.device_code} status={status}')
    return jsonify({'success': True, 'device': _device_json(dev)})


@admin_bp.route('/users/<int:user_id>/status', methods=['POST'])
def set_status(user_id):
    data = request.get_json(silent=True) or {}
    status = str(data.get('status') or 'Active').title()
    if status not in ('Active', 'Disabled'):
        return json_error(400, 'invalid', 'Status must be Active or Disabled.')
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id and status == 'Disabled':
        return json_error(400, 'invalid', 'You cannot disable yourself.')
    user.status = status
    if status == 'Disabled':
        user.bump_session()
    db.session.commit()
    log_action(current_user.id, 'set_status', f'user_id={user_id} status={status}')
    return jsonify({'success': True, 'status': status})
