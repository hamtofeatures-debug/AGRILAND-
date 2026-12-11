"""Authentication: Google Sign-In only. There are no passwords in this application."""
import hmac
import secrets

from flask import Blueprint, current_app, jsonify, request, session
from flask_login import current_user, login_required, login_user, logout_user

from app import db
from app.models.user import User
from app.security import (clean_email, clean_phone, clean_text, client_ip, csrf_guard,
                          ensure_csrf_token, json_error, limiter, too_many)
from app.services import google_auth

auth_bp = Blueprint('auth', __name__)

# Sign-in itself needs no CSRF token (there is no session to protect yet); it is protected by the
# one-time nonce bound to the session instead.
CSRF_EXEMPT = {'auth.google_login'}


@auth_bp.before_request
def _csrf():
    if request.endpoint in CSRF_EXEMPT:
        return None
    return csrf_guard()


def _user_json(user):
    return {'id': user.id, 'name': user.name, 'email': user.email, 'phone': user.phone,
            'role': user.role or 'user', 'is_admin': user.is_admin, 'status': user.status or 'Active'}


@auth_bp.route('/csrf', methods=['GET'])
def csrf_token():
    return jsonify({'success': True, 'csrf_token': ensure_csrf_token()})


@auth_bp.route('/google/nonce', methods=['GET'])
def google_nonce():
    """One-time value the browser passes to Google; the ID token must echo it back."""
    nonce = secrets.token_urlsafe(24)
    session['google_nonce'] = nonce
    return jsonify({'success': True, 'nonce': nonce})


@auth_bp.route('/google', methods=['POST'])
def google_login():
    """Verify a Google ID token, then sign in (creating the account on first use)."""
    cfg = current_app.config
    client_id = cfg.get('GOOGLE_CLIENT_ID')
    if not client_id:
        return json_error(503, 'not_configured', 'Google Sign-In is not configured on this server.')

    ok, wait = limiter.hit('google:' + client_ip(), cfg['LOGIN_LIMIT'], cfg['LOGIN_WINDOW'])
    if not ok:
        return too_many(wait)

    data = request.get_json(silent=True) or {}
    token = data.get('credential')
    if not token or not isinstance(token, str) or len(token) > 5000:
        return json_error(400, 'invalid', 'Missing Google credential.')

    expected_nonce = session.pop('google_nonce', None)        # single use, even if verification fails
    try:
        claims = google_auth.verify_google_credential(token, client_id)
    except ValueError:
        return json_error(401, 'google_failed', 'Could not verify your Google sign-in. Please try again.')

    got_nonce = str(claims.get('nonce') or '')
    if not expected_nonce or not got_nonce or not hmac.compare_digest(expected_nonce, got_nonce):
        return json_error(401, 'google_failed', 'Sign-in expired. Please try again.')
    if claims.get('email_verified') not in (True, 'true'):
        return json_error(401, 'google_failed', 'Your Google email address is not verified.')

    sub = clean_text(claims.get('sub'), 64)
    email = clean_email(claims.get('email'))
    if not sub or not email:
        return json_error(400, 'invalid', 'Your Google account did not provide an email address.')

    user = User.query.filter_by(google_sub=sub).first()
    if user is None:
        user = User.query.filter_by(email=email).first()
        if user is not None:
            if user.google_sub and user.google_sub != sub:
                # Same email, different Google account: never hand the existing account over.
                return json_error(403, 'account_mismatch', 'This email is linked to a different Google account.')
            user.google_sub = sub                              # first Google login for a pre-existing account
        else:
            user = User(name=clean_text(claims.get('name') or email.split('@')[0], 120, 'AGRILAND user'),
                        email=email, google_sub=sub, role='user')
            db.session.add(user)
    elif user.email != email:
        user.email = email                                     # user changed their Google email

    if email in cfg['ADMIN_EMAILS'] and not user.is_admin:
        user.role = 'admin'
    if not user.is_active:
        db.session.rollback()
        return json_error(403, 'disabled', 'This account is disabled. Contact an administrator.')
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return json_error(500, 'server_error', 'Could not sign you in. Please try again.')

    session.pop('csrf_token', None)                            # fresh CSRF token for the signed-in session
    login_user(user, remember=True)
    ensure_csrf_token()
    return jsonify({'success': True, 'user': _user_json(user)})


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    from app.models.chat import ChatSession
    from app.services import spora_media
    for chat in ChatSession.query.filter_by(user_id=current_user.id, is_temporary=True).all():
        spora_media.purge_session_files(chat)
        db.session.delete(chat)          # also removes its messages and attachment rows
    db.session.commit()
    session.clear()
    logout_user()      # after clear(): it must set the flag that deletes the remember-me cookie
    return jsonify({'success': True})


@auth_bp.route('/me')
def me():
    if not current_user.is_authenticated:
        return jsonify({'authenticated': False})
    return jsonify({'authenticated': True, 'user': _user_json(current_user)})


@auth_bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile_update():
    if request.method == 'GET':
        return jsonify({'success': True, 'user': _user_json(current_user)})
    data = request.get_json(silent=True) or {}
    if 'name' in data:
        name = clean_text(data.get('name'), 120)
        if not name:
            return json_error(400, 'invalid', 'Name cannot be empty.')
        current_user.name = name
    if 'phone' in data:
        phone = clean_phone(data.get('phone'))
        if phone is False:
            return json_error(400, 'invalid', 'Phone number looks invalid.')
        current_user.phone = phone
    db.session.commit()
    return jsonify({'success': True, 'user': _user_json(current_user)})
