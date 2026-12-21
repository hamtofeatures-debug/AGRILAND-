"""The admin panel runs the platform (accounts, SoilScan devices, audit log). It has nothing to do with land mapping,
soil results, crop suitability or investment, and nobody can be given or stripped of a role from inside the app."""
import os
import re

from app import db
from app.models.sampling import Device

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


def uid(client):
    return client.get('/api/auth/me').get_json()['user']['id']


# ------------------------------------------------------------------ no roles in the admin section
def test_nobody_can_be_given_or_stripped_of_a_role_from_the_app(alice, admin):
    target = uid(alice)
    for role in ('admin', 'user'):
        r = admin.post(f'/api/admin/users/{target}/role', {'role': role})
        assert r.status_code in (404, 405), r.status_code
    assert alice.get('/api/admin/users').status_code == 403                       # still a farmer
    assert alice.get('/api/auth/me').get_json()['user']['is_admin'] is False


def test_the_account_list_does_not_show_roles(alice, bob, admin):
    users = admin.get('/api/admin/users').get_json()['users']
    assert len(users) == 3
    assert all(set(u) == {'id', 'name', 'email', 'status', 'phone', 'created_at'} for u in users)


def test_the_only_way_to_become_an_admin_is_the_server_setting(make_client):
    c = make_client()
    assert c.google_login('stranger@test.local').get_json()['user']['is_admin'] is False
    assert make_client().google_login('admin@test.local').get_json()['user']['is_admin'] is True     # ADMIN_EMAILS


# ------------------------------------------------------------------ no land, soil, suitability or investment
def test_the_summary_is_about_operations_only(admin):
    stats = admin.get('/api/admin/summary').get_json()['stats']
    assert set(stats) == {'users', 'active_users', 'disabled_users', 'devices', 'calibrated_devices', 'events_24h'}


def test_the_summary_numbers_are_right(app, alice, bob, admin):
    assert alice.post('/api/devices', {'device_code': 'SCAN-0001'}).status_code == 200
    assert bob.post('/api/devices', {'device_code': 'SCAN-0002'}).status_code == 200
    with app.app_context():
        Device.query.filter_by(device_code='SCAN-0001').first().calibration_status = 'Calibrated'
        db.session.commit()
    before = admin.get('/api/admin/summary').get_json()['stats']
    assert before['users'] == 3 and before['active_users'] == 3 and before['disabled_users'] == 0
    assert before['devices'] == 2 and before['calibrated_devices'] == 1
    assert admin.post(f'/api/admin/users/{uid(bob)}/status', {'status': 'Disabled'}).status_code == 200
    after = admin.get('/api/admin/summary').get_json()['stats']
    assert after['active_users'] == 2 and after['disabled_users'] == 1
    assert after['events_24h'] >= 1                                              # the disabling was written to the audit log


def test_the_admin_api_has_no_land_endpoints(alice, admin):
    for url in ('/api/admin/parcels', '/api/admin/plots', '/api/admin/assessments', '/api/admin/soil-readings',
                '/api/admin/investments'):
        assert admin.get(url).status_code == 404, url


def test_the_admin_screen_and_script_show_no_land_or_role_information(app):
    html = app.test_client().get('/').get_data(as_text=True)
    section = html[html.index('<section id="view-admin"'):html.index('</section>', html.index('<section id="view-admin"'))]
    script = read('app', 'static', 'js', 'admin.js')
    for text in (section, script):
        for forbidden in ('parcel', 'Parcel', 'assess', 'Assess', 'soil', 'Soil readings', 'Farmers', 'SPORA chats',
                          'invest', 'Make admin', 'Make user', '/role', 'data-role'):
            assert forbidden not in text.replace('SoilScan', ''), forbidden
    assert re.findall(r'id="(adm-[a-z]+)"', section) == [
        'adm-users', 'adm-active', 'adm-disabled', 'adm-devices', 'adm-calibrated', 'adm-events']


# ------------------------------------------------------------------ what an admin can still do, and who cannot
def test_admins_still_enable_and_disable_accounts(alice, admin):
    target = uid(alice)
    assert admin.post(f'/api/admin/users/{target}/status', {'status': 'Disabled'}).status_code == 200
    assert alice.get('/api/plots').status_code == 401                              # signed out at once
    assert admin.post(f'/api/admin/users/{target}/status', {'status': 'Active'}).status_code == 200
    assert admin.post(f'/api/admin/users/{target}/status', {'status': 'Banana'}).status_code == 400
    assert any(e['action'] == 'set_status' for e in admin.get('/api/admin/audit').get_json()['events'])


def test_every_admin_route_is_closed_to_farmers_and_visitors(alice, make_client):
    stranger = make_client()
    for url in ('/api/admin/summary', '/api/admin/users', '/api/admin/audit', '/api/admin/devices'):
        assert alice.get(url).status_code == 403, url
        assert stranger.get(url).status_code == 401, url
    assert alice.post(f'/api/admin/users/{uid(alice)}/status', {'status': 'Disabled'}).status_code == 403


# ------------------------------------------------------------------ device fleet administration
def test_the_device_list_has_fleet_details(alice, admin):
    alice.post('/api/devices', {'device_code': 'SCAN-1001', 'label': 'Field unit'})
    devices = admin.get('/api/admin/devices').get_json()['devices']
    assert len(devices) == 1
    d = devices[0]
    for key in ('owner_email', 'state', 'key_prefix', 'firmware_version', 'last_seen', 'valid_until', 'days_left'):
        assert key in d
    assert d['owner_email'] == 'alice@test.local'
    assert d['state'] == 'Not calibrated'


def test_admin_can_register_a_device(alice, admin):
    r = admin.post('/api/admin/devices', {'device_code': 'scan-2002', 'label': 'New unit',
                                          'owner_id': uid(alice), 'firmware_version': '2.4.1'})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()['device']
    assert body['device_code'] == 'SCAN-2002'
    assert body['owner_email'] == 'alice@test.local'
    assert body['api_key'].startswith('agl_')          # plain key shown exactly once
    listed = admin.get('/api/admin/devices').get_json()['devices']
    assert 'api_key' not in listed[0]
    assert admin.post('/api/admin/devices', {'device_code': 'SCAN-2002'}).status_code == 409
    assert admin.post('/api/admin/devices', {'device_code': 'x'}).status_code == 400
    assert admin.post('/api/admin/devices', {'device_code': 'SCAN-2003', 'owner_id': 99999}).status_code == 400


def test_admin_can_retire_and_reactivate_a_device(alice, admin):
    device_id = alice.post('/api/devices', {'device_code': 'SCAN-3003'}).get_json()['id']
    assert admin.post(f'/api/admin/devices/{device_id}/status', {'status': 'Retired'}).status_code == 200
    d = admin.get('/api/admin/devices').get_json()['devices'][0]
    assert d['status'] == 'Retired'
    assert admin.post(f'/api/admin/devices/{device_id}/status', {'status': 'Active'}).status_code == 200
    assert admin.post(f'/api/admin/devices/{device_id}/status', {'status': 'Broken'}).status_code == 400
    assert alice.post(f'/api/admin/devices/{device_id}/status', {'status': 'Retired'}).status_code == 403
    assert any(e['action'] == 'device_status' for e in admin.get('/api/admin/audit').get_json()['events'])


def test_register_and_retire_are_closed_to_farmers(alice):
    assert alice.post('/api/admin/devices', {'device_code': 'SCAN-4004'}).status_code == 403


def test_admins_land_on_the_admin_dashboard_by_default():
    src = read('app', 'static', 'js', 'auth-gate.js')
    assert "user.is_admin ? 'admin' : 'home'" in src
    assert "AgrilandShowView('home')" not in src           # no forced farmer Home after sign-in


def test_farmer_areas_are_closed_to_admins():
    nav = read('app', 'static', 'js', 'nav.js')
    assert "window.AGRILAND_IS_ADMIN && name !== 'admin'" in nav
    gate = read('app', 'static', 'js', 'auth-gate.js')
    assert "classList.toggle('admin-shell'" in gate
    css = read('app', 'static', 'css', 'agriland.css')
    assert 'body.admin-shell .bottom-nav' in css
