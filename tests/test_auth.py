import json

from conftest import CLIENT_ID


def me(client):
    return client.get('/api/auth/me').get_json()


# ------------------------------------------------------------------ Google-only
def test_there_are_no_password_endpoints(make_client, alice):
    c = make_client()
    for url in ('/api/auth/register', '/api/auth/login', '/api/auth/change-password'):
        assert c.post(url, {'email': 'a@b.co', 'password': 'Whatever-123'}, csrf=False).status_code in (404, 405), url
    uid = alice.get('/api/auth/me').get_json()['user']['id']
    assert alice.post(f'/api/admin/users/{uid}/reset-password', {}).status_code in (403, 404, 405)


def test_first_google_login_creates_the_account(make_client):
    c = make_client()
    r = c.google_login('new@test.local', 'New Farmer')
    assert r.status_code == 200 and r.get_json()['user']['email'] == 'new@test.local'
    assert r.get_json()['user']['role'] == 'user'
    assert me(c)['authenticated'] and me(c)['user']['name'] == 'New Farmer'


def test_second_login_reuses_the_same_account(make_client):
    a, b = make_client(), make_client()
    first = a.google_login('same@test.local').get_json()['user']['id']
    second = b.google_login('same@test.local').get_json()['user']['id']
    assert first == second


def test_admin_email_becomes_admin_others_do_not(admin, alice):
    assert me(admin)['user']['is_admin'] is True
    assert me(alice)['user']['is_admin'] is False
    assert alice.get('/api/admin/users').status_code == 403
    assert admin.get('/api/admin/users').status_code == 200


def test_admin_email_match_is_case_insensitive_via_normalisation(make_client):
    c = make_client()
    assert c.google_login('Admin@Test.Local').get_json()['user']['is_admin'] is True


def test_unverified_google_email_is_refused(make_client):
    r = make_client().google_login('x@test.local', email_verified=False)
    assert r.status_code == 401


def test_wrong_audience_or_forged_token_is_refused(make_client):
    c = make_client()
    assert c.google_login('x@test.local', aud='someone-elses-app').status_code == 401
    assert c.google_login('x@test.local', forged=True).status_code == 401
    assert c.c.post('/api/auth/google', json={'credential': 'not-json'}).status_code == 401
    assert c.c.post('/api/auth/google', json={}).status_code == 400


def test_nonce_is_required_and_single_use(make_client):
    c = make_client()
    assert c.google_login('x@test.local', nonce=None).status_code == 401           # no nonce in token
    assert c.google_login('x@test.local', nonce='guessed-value').status_code == 401  # wrong nonce
    nonce = c.c.get('/api/auth/google/nonce').get_json()['nonce']
    token = json.dumps({'sub': 's1', 'email': 'x@test.local', 'email_verified': True,
                        'name': 'X', 'aud': CLIENT_ID, 'nonce': nonce})
    assert c.c.post('/api/auth/google', json={'credential': token}).status_code == 200
    replay = make_client()                                                          # attacker replays the token
    replay.c.get('/api/auth/google/nonce')
    assert replay.c.post('/api/auth/google', json={'credential': token}).status_code == 401


def test_nonce_is_consumed_even_when_login_fails(make_client):
    c = make_client()
    nonce = c.c.get('/api/auth/google/nonce').get_json()['nonce']
    c.google_login('x@test.local', nonce=nonce, email_verified=False)
    assert c.google_login('x@test.local', nonce=nonce).status_code == 401


def test_same_email_different_google_account_is_not_taken_over(make_client):
    make_client().google_login('victim@test.local', sub='google-sub-1')
    r = make_client().google_login('victim@test.local', sub='google-sub-ATTACKER')
    assert r.status_code == 403 and r.get_json()['error'] == 'account_mismatch'


def test_changed_google_email_follows_the_account(make_client):
    c = make_client()
    uid = c.google_login('old@test.local', sub='stable-sub').get_json()['user']['id']
    r = make_client().google_login('new@test.local', sub='stable-sub')
    assert r.get_json()['user']['id'] == uid and r.get_json()['user']['email'] == 'new@test.local'


def test_existing_account_is_linked_on_first_google_login(app, make_client):
    from app import db
    from app.models.user import User
    with app.app_context():
        db.session.add(User(name='Old', email='legacy@test.local', role='user'))
        db.session.commit()
    c = make_client()
    r = c.google_login('legacy@test.local', sub='now-linked')
    assert r.status_code == 200
    with app.app_context():
        assert User.query.filter_by(email='legacy@test.local').one().google_sub == 'now-linked'


def test_not_configured_means_nobody_can_sign_in(app, make_client):
    app.config['GOOGLE_CLIENT_ID'] = ''
    assert make_client().google_login('x@test.local').status_code == 503


def test_google_login_is_rate_limited(app, make_client):
    app.config['LOGIN_LIMIT'] = 3
    c = make_client()
    codes = [c.google_login('x@test.local', nonce=None).status_code for _ in range(6)]
    assert 429 in codes


# ------------------------------------------------------------------ sessions / CSRF
def test_api_requires_login(make_client):
    c = make_client()
    assert c.get('/api/plots').status_code == 401
    assert c.get('/api/reports').status_code == 401


def test_csrf_required_on_writes(alice):
    assert alice.post('/api/plots', {'name': 'x'}, csrf=False).status_code == 400
    assert alice.post('/api/auth/logout', csrf=False).status_code == 400
    assert alice.post('/api/auth/profile', {'name': 'x'}, csrf=False).status_code == 400


def test_wrong_csrf_token_rejected(alice):
    r = alice.c.post('/api/plots', json={}, headers={'X-CSRFToken': 'nope'})
    assert r.status_code == 400 and r.get_json()['error'] == 'csrf_failed'


def test_logout_ends_the_session(alice):
    assert alice.post('/api/auth/logout').status_code == 200
    assert alice.get('/api/plots').status_code == 401


def test_profile_edit(alice):
    r = alice.post('/api/auth/profile', {'name': 'Alice Akello', 'phone': '+256 700 000000'})
    assert r.get_json()['user']['name'] == 'Alice Akello'
    assert alice.post('/api/auth/profile', {'phone': '<script>'}).status_code == 400
    assert alice.post('/api/auth/profile', {'name': '  '}).status_code == 400


def test_disabled_user_is_kicked_out_immediately(make_client, alice, admin):
    uid = me(alice)['user']['id']
    assert admin.post(f'/api/admin/users/{uid}/status', {'status': 'Disabled'}).status_code == 200
    assert alice.get('/api/plots').status_code == 401
    r = make_client().google_login('alice@test.local')
    assert r.status_code == 403 and r.get_json()['error'] == 'disabled'
    assert admin.post(f'/api/admin/users/{uid}/status', {'status': 'Active'}).status_code == 200
    assert make_client().google_login('alice@test.local').status_code == 200


def test_admin_routes_blocked_for_farmers(alice, make_client):
    assert alice.get('/api/admin/users').status_code == 403
    assert make_client().get('/api/admin/users').status_code == 401
    assert alice.get('/api/admin/calibration/devices').status_code == 403


def test_admin_cannot_demote_or_disable_self(admin):
    uid = me(admin)['user']['id']
    assert admin.post(f'/api/admin/users/{uid}/role', {'role': 'user'}).status_code == 400
    assert admin.post(f'/api/admin/users/{uid}/status', {'status': 'Disabled'}).status_code == 400


def test_security_headers_and_google_csp(app):
    r = app.test_client().get('/')
    csp = r.headers['Content-Security-Policy']
    assert r.headers['X-Content-Type-Options'] == 'nosniff'
    assert "script-src 'self' https://accounts.google.com/gsi/client" in csp
    assert 'unsafe-inline' not in csp.split('script-src')[1].split(';')[0]
    assert app.test_client().get('/api/config').headers['Cache-Control'] == 'no-store'


def test_service_worker_and_healthz(app):
    c = app.test_client()
    sw = c.get('/sw.js')
    assert b'__BUILD__' not in sw.data and sw.headers['Cache-Control'] == 'no-cache'
    assert c.get('/healthz').get_json() == {'status': 'ok'}


def test_page_has_only_google_sign_in(app):
    html = app.test_client().get('/').get_data(as_text=True)
    assert 'google-signin-btn' in html
    for gone in ('auth-pass', 'auth-email', 'type="password"', 'Change password', 'Create an account'):
        assert gone not in html, gone


def test_production_refuses_to_start_without_google_client_id(tmp_path):
    import pytest
    from app import create_app
    from config import Config

    class Prod(Config):
        IS_PRODUCTION = True
        AUTO_MIGRATE = False
        GOOGLE_CLIENT_ID = ''
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'p.db')
    with pytest.raises(RuntimeError):
        create_app(Prod)


def test_role_change_kicks_user_out(make_client, alice, admin):
    uid = me(alice)['user']['id']
    assert admin.post(f'/api/admin/users/{uid}/role', {'role': 'admin'}).status_code == 200
    assert alice.get('/api/plots').status_code == 401
    promoted = make_client()
    assert promoted.google_login('alice@test.local').status_code == 200
    assert me(promoted)['user']['is_admin'] is True
    assert admin.post(f'/api/admin/users/{uid}/role', {'role': 'user'}).status_code == 200
    assert promoted.get('/api/plots').status_code == 401
