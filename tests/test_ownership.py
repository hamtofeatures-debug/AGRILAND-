from conftest import GOOD_SOIL, make_plot

PLOT_GETS = ['', '/soil', '/passport', '/passport.pdf', '/enterprise', '/sampling-points', '/climate']


def test_user_cannot_read_anothers_parcel(alice, bob):
    pid = make_plot(alice)
    for suffix in PLOT_GETS:
        assert bob.get(f'/api/plots/{pid}{suffix}').status_code == 404, suffix
        assert alice.get(f'/api/plots/{pid}{suffix}').status_code == 200, suffix


def test_user_cannot_write_to_anothers_parcel(alice, bob):
    pid = make_plot(alice)
    assert bob.post(f'/api/plots/{pid}/soil', GOOD_SOIL).status_code == 404
    assert bob.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 404
    assert bob.post(f'/api/plots/{pid}/enterprise', {}).status_code == 404
    assert bob.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5}).status_code == 404
    assert bob.post(f'/api/plots/{pid}/climate', {'avg_temp_c': 20}).status_code == 404


def test_lists_only_show_own_data(alice, bob):
    pid = make_plot(alice, 'Alice farm')
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    assert bob.get('/api/plots').get_json() == []
    assert bob.get('/api/reports').get_json()['reports'] == []
    assert len(alice.get('/api/plots').get_json()) == 1
    assert len(alice.get('/api/reports').get_json()['reports']) == 1


def test_alerts_do_not_leak(alice, bob):
    make_plot(alice, 'Secret farm name')
    assert 'Secret farm name' not in bob.get('/api/alerts').get_data(as_text=True)


def test_spora_context_cannot_read_foreign_parcel(app, alice, bob):
    from app.routes.api import _enrich_spora_context
    from flask_login import login_user
    from app import db
    from app.models.user import User
    pid = make_plot(alice, 'Alice farm')
    with app.test_request_context():
        login_user(User.query.filter_by(email='bob@test.local').first())
        assert 'plot' not in _enrich_spora_context({}, pid)
    with app.test_request_context():
        login_user(User.query.filter_by(email='alice@test.local').first())
        assert _enrich_spora_context({}, pid)['plot']['name'] == 'Alice farm'


def test_spora_chat_ignores_foreign_plot_id(alice, bob):
    pid = make_plot(alice)
    r = bob.post('/api/spora', {'message': 'hello', 'plot_id': pid})
    assert r.status_code == 200
    chats = bob.get('/api/spora/chats').get_json()['chats']
    assert chats and chats[0]['plot_id'] is None


def test_chats_are_private(alice, bob):
    cid = alice.post('/api/spora', {'message': 'hi'}).get_json()['chat_id']
    assert bob.get(f'/api/spora/chats/{cid}').status_code == 404
    assert bob.c.delete(f'/api/spora/chats/{cid}', headers={'X-CSRFToken': bob.token()}).status_code == 404


def test_devices_are_scoped_and_unique(alice, bob):
    assert alice.post('/api/devices', {'device_code': 'SCAN-0001'}).status_code == 200
    assert alice.post('/api/devices', {'device_code': 'scan-0001'}).get_json()['already_yours']
    assert bob.post('/api/devices', {'device_code': 'SCAN-0001'}).status_code == 409
    assert bob.get('/api/devices').get_json()['devices'] == []
    assert len(alice.get('/api/devices').get_json()['devices']) == 1


def test_admin_can_see_everything(alice, admin):
    pid = make_plot(alice)
    assert admin.get(f'/api/plots/{pid}').status_code == 200
    assert admin.get('/api/admin/parcels').status_code == 404        # the admin panel no longer lists land


def test_legacy_ownerless_plot_hidden_from_farmers(app, alice, admin):
    from app import db
    from app.models.land import Plot
    with app.app_context():
        p = Plot(name='Old', area_ha=1)
        db.session.add(p)
        db.session.commit()
        pid = p.id
    assert alice.get(f'/api/plots/{pid}').status_code == 404
    assert admin.get(f'/api/plots/{pid}').status_code == 200


def test_admin_cannot_write_to_farmers_parcel(alice, admin):
    pid = make_plot(alice)
    assert admin.post(f'/api/plots/{pid}/soil', GOOD_SOIL).status_code == 404
    assert admin.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/enterprise', {}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/climate', {'avg_temp_c': 20}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/climate/auto', {}).status_code == 404
    assert admin.get(f'/api/plots/{pid}/climate').status_code == 404


def test_admin_cannot_delete_parcels(alice, admin, app):
    from app import db
    from app.models.land import Plot
    pid = make_plot(alice, 'Alice farm')
    assert admin.c.delete(f'/api/plots/{pid}', headers={'X-CSRFToken': admin.token()}).status_code == 403
    with app.app_context():
        legacy = Plot(name='Legacy', area_ha=1)
        db.session.add(legacy)
        db.session.commit()
        legacy_id = legacy.id
    assert admin.get(f'/api/plots/{legacy_id}').status_code == 200
    assert admin.c.delete(f'/api/plots/{legacy_id}', headers={'X-CSRFToken': admin.token()}).status_code == 403
    with app.app_context():
        assert db.session.get(Plot, pid) is not None
        assert db.session.get(Plot, legacy_id) is not None


def test_admin_personal_lists_are_scoped_to_the_admin(alice, admin):
    pid = make_plot(alice, 'Secret farm name')
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    alice.post('/api/devices', {'device_code': 'SCAN-7701'})
    assert admin.get('/api/plots').get_json() == []
    assert admin.get('/api/reports').get_json()['reports'] == []
    assert admin.get('/api/devices').get_json()['devices'] == []
    assert 'Secret farm name' not in admin.get('/api/alerts').get_data(as_text=True)


def test_admin_cannot_act_on_farmers_devices(alice, admin):
    device_id = alice.post('/api/devices', {'device_code': 'SCAN-7702'}).get_json()['id']
    assert admin.post(f'/api/devices/{device_id}/disarm', {}).status_code == 404
    assert admin.post(f'/api/devices/{device_id}/rotate-key', {}).status_code == 404
    assert admin.post(f'/api/devices/{device_id}/arm', {}).status_code == 404
    own_pid = make_plot(admin, 'Admin farm')
    r = admin.post(f'/api/plots/{own_pid}/soil', {
        **GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'device_id': 'SCAN-7702'})
    assert r.status_code == 400 and r.get_json()['error'] == 'device_required'
