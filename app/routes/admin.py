from flask import Blueprint, jsonify, request
from flask_login import current_user

from app import db
from app.models.assessment import Assessment
from app.models.chat import ChatSession
from app.models.land import Plot
from app.models.sampling import Device
from app.models.soil import SoilReading
from app.models.user import User
from app.security import csrf_guard, json_error
from app.services.audit import log_action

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
    return jsonify({'success': True, 'stats': {
        'users': User.query.count(),
        'admins': User.query.filter_by(role='admin').count(),
        'farmers': User.query.filter(User.role != 'admin').count(),
        'parcels': Plot.query.count(),
        'soil_readings': SoilReading.query.count(),
        'assessments': Assessment.query.count(),
        'spora_chats': ChatSession.query.count(),
    }})


@admin_bp.route('/users')
def users():
    rows = User.query.order_by(User.created_at.desc()).limit(200).all()
    return jsonify({'success': True, 'users': [{
        'id': u.id, 'name': u.name, 'email': u.email, 'role': u.role or 'user',
        'status': u.status or 'Active', 'phone': u.phone, 'created_at': _iso(u.created_at),
    } for u in rows]})


@admin_bp.route('/users/<int:user_id>/role', methods=['POST'])
def set_role(user_id):
    data = request.get_json(silent=True) or {}
    role = str(data.get('role') or 'user').lower()
    if role not in ('user', 'admin'):
        return json_error(400, 'invalid', 'Role must be user or admin.')
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id and role != 'admin':
        return json_error(400, 'invalid', 'You cannot remove your own admin role.')
    user.role = role
    db.session.commit()
    log_action(current_user.id, 'set_role', f'user_id={user_id} role={role}')
    return jsonify({'success': True, 'user_id': user.id, 'role': user.role})


@admin_bp.route('/parcels')
def parcels():
    rows = Plot.query.order_by(Plot.created_at.desc()).limit(100).all()
    return jsonify({'success': True, 'parcels': [{
        'id': p.id, 'name': p.name, 'owner_name': p.owner_name, 'user_id': p.user_id,
        'country': p.country, 'region': p.region, 'area_ha': p.area_ha,
        'status': p.status, 'created_at': _iso(p.created_at),
    } for p in rows]})


@admin_bp.route('/audit')
def audit():
    from app.models.sampling import AuditEvent
    rows = AuditEvent.query.order_by(AuditEvent.created_at.desc()).limit(100).all()
    return jsonify({'success': True, 'events': [{
        'id': e.id, 'user_id': e.user_id, 'action': e.action, 'detail': e.detail,
        'created_at': _iso(e.created_at),
    } for e in rows]})


@admin_bp.route('/devices')
def admin_devices():
    rows = Device.query.order_by(Device.registered_at.desc()).all()
    return jsonify({'success': True, 'devices': [{
        'id': d.id, 'device_code': d.device_code, 'label': d.label, 'owner_id': d.owner_id,
        'status': d.status, 'calibration_status': d.calibration_status,
    } for d in rows]})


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


@admin_bp.route('/spora/stats')
def spora_stats():
    """How well SPORA is doing, as COUNTS only. No message text is returned: farmers' chats stay private."""
    from sqlalchemy import func
    from app.models.chat import ChatMessage
    bot = ChatMessage.query.filter(ChatMessage.role == 'assistant', ChatMessage.intent.isnot(None))
    by_intent = dict(db.session.query(ChatMessage.intent, func.count(ChatMessage.id))
                     .filter(ChatMessage.role == 'assistant', ChatMessage.intent.isnot(None))
                     .group_by(ChatMessage.intent).all())
    total = sum(by_intent.values())
    fallback = by_intent.get('fallback', 0)
    down = dict(db.session.query(ChatMessage.intent, func.count(ChatMessage.id))
                .filter(ChatMessage.role == 'assistant', ChatMessage.feedback == -1)
                .group_by(ChatMessage.intent).all())
    return jsonify({'success': True, 'answers': total, 'not_understood': fallback,
                    'not_understood_rate': round(fallback / total, 3) if total else None,
                    'thumbs_up': bot.filter(ChatMessage.feedback == 1).count(),
                    'thumbs_down': bot.filter(ChatMessage.feedback == -1).count(),
                    'thumbs_down_by_topic': down, 'by_topic': by_intent})
