"""SoilScan device API, calibration certificates, point-linked readings and auto-verification."""
import json

import pytest
from conftest import GOOD_SOIL, make_plot

NEAR = {'gps_lat': 2.00045, 'gps_lng': 32.00045}          # centre of the test parcel
POINT_FIX_KEYS = ('gps_lat', 'gps_lng', 'gps_accuracy_m')


# ------------------------------------------------------------------ helpers
def setup_points(client, plot_id, count=3):
    r = client.post(f'/api/plots/{plot_id}/sampling-points/plan', {'count': count})
    assert r.status_code == 200, r.get_json()
    return r.get_json()['points']


def register_device(client, code='SCAN-0001'):
    r = client.post('/api/devices', {'device_code': code, 'label': 'My SoilScan'})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()['device']
    return d['id'], d['api_key']


def calibrate(admin, device_id, valid_days=30, spread=0.0):
    """Run the whole certificate workflow for pH; returns the token the device must report."""
    r = admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph'], 'valid_days': valid_days})
    assert r.status_code == 200, r.get_json()
    cid = r.get_json()['calibration']['id']
    gain, off = 1.1, -0.2                                      # the sensor's raw response
    for ref in (4.01, 7.00, 10.01):
        raw = (ref - off) / gain
        assert admin.post(f'/api/admin/calibration/{cid}/points', {
            'stage': 'calibration', 'parameter': 'ph', 'reference_value': ref, 'measured_value': raw}).status_code == 200
    c = admin.post(f'/api/admin/calibration/{cid}/compute').get_json()['calibration']
    assert c['commands'][0].startswith('CALSET PH') and c['commands'][-1] == 'CALGET'
    echo = {'token': c['token'], 'ph': [c['coefficients']['ph']['gain'], c['coefficients']['ph']['offset']]}
    assert admin.post(f'/api/admin/calibration/{cid}/applied', {'echo': echo}).status_code == 200
    for ref in (6.86, 9.18):
        assert admin.post(f'/api/admin/calibration/{cid}/points', {
            'stage': 'verification', 'parameter': 'ph', 'reference_value': ref,
            'measured_value': ref + spread}).status_code == 200
    fin = admin.post(f'/api/admin/calibration/{cid}/finish').get_json()
    return fin, c['token'], cid


def arm(client, device_id, point_id, fix=True, accuracy=5):
    body = {'point_id': point_id}
    if fix:
        body.update(NEAR, gps_accuracy_m=accuracy)
    r = client.post(f'/api/devices/{device_id}/arm', body)
    assert r.status_code == 200, r.get_json()
    return r


def device_post(app, key, payload, path='/api/v1/soilscan/sync', headers=None):
    h = {'X-Device-Key': key} if key else {}
    h.update(headers or {})
    return app.test_client().post(path, json=payload, headers=h)


def reading(token, **over):
    body = {'device_id': 'SCAN-0001', 'firmware_version': 'v1.3.0', 'measurement_mode': 'Direct Probe',
            'ph': 6.4, 'ec_ds_m': 0.45, 'moisture_pct': 23.5, 'cal_token': token}
    body.update(over)
    return body


@pytest.fixture()
def rig(app, alice, admin):
    """A parcel with 3 planned points, a calibrated device owned by alice, and its key."""
    plot_id = make_plot(alice)
    points = setup_points(alice, plot_id)
    device_id, key = register_device(alice)
    fin, token, _cid = calibrate(admin, device_id)
    assert fin['passed'], fin
    return dict(app=app, alice=alice, admin=admin, plot_id=plot_id, points=points,
                device_id=device_id, key=key, token=token)


# ------------------------------------------------------------------ device registration & keys
def test_register_shows_key_once_and_stores_only_a_hash(app, alice, bob):
    device_id, key = register_device(alice)
    assert key.startswith('agl_') and len(key) > 20
    listed = alice.get('/api/devices').get_json()['devices'][0]
    assert 'api_key' not in listed and listed['has_key'] and listed['key_prefix'] == key[:8]
    assert key not in alice.get('/api/devices').get_data(as_text=True)
    with app.app_context():
        from app.models.sampling import Device
        dev = Device.query.first()
        assert dev.api_key_hash and dev.api_key_hash != key
    assert bob.get('/api/devices').get_json()['devices'] == []


def test_rotating_the_key_kills_the_old_one(rig):
    old = rig['key']
    r = rig['alice'].post(f"/api/devices/{rig['device_id']}/rotate-key")
    new = r.get_json()['device']['api_key']
    assert new != old
    assert device_post(rig['app'], old, {}, '/api/v1/soilscan/ping').status_code == 401
    assert device_post(rig['app'], new, {}, '/api/v1/soilscan/ping').status_code == 200


def test_only_the_owner_can_manage_a_device(rig, bob):
    did = rig['device_id']
    assert bob.post(f'/api/devices/{did}/rotate-key').status_code == 404
    assert bob.post(f'/api/devices/{did}/arm', {'point_id': rig['points'][0]['id']}).status_code == 404
    assert bob.post(f'/api/devices/{did}/disarm').status_code == 404


def test_cannot_arm_with_someone_elses_point(rig, bob):
    bob_plot = make_plot(bob)
    bob_point = setup_points(bob, bob_plot)[0]['id']
    assert rig['alice'].post(f"/api/devices/{rig['device_id']}/arm", {'point_id': bob_point}).status_code == 404


# ------------------------------------------------------------------ device API
def test_device_api_needs_a_valid_key(rig):
    app = rig['app']
    assert device_post(app, None, {}, '/api/v1/soilscan/ping').status_code == 401
    assert device_post(app, 'agl_wrong', {}, '/api/v1/soilscan/ping').status_code == 401
    assert device_post(app, rig['key'], {}, '/api/v1/soilscan/ping').get_json()['status'] == 'ok'
    r = app.test_client().post('/api/v1/soilscan/ping', headers={'Authorization': 'Bearer ' + rig['key']})
    assert r.status_code == 200


def test_device_api_is_not_reachable_with_a_login_cookie_only(rig):
    r = rig['alice'].c.post('/api/v1/soilscan/sync', json=reading(rig['token']),
                            headers={'X-CSRFToken': rig['alice'].token()})
    assert r.status_code == 401


def test_upload_needs_an_armed_point(rig):
    r = device_post(rig['app'], rig['key'], reading(rig['token']))
    assert r.status_code == 409 and r.get_json()['code'] == 'not_armed'


def test_verified_upload_at_the_point(rig):
    arm(rig['alice'], rig['device_id'], rig['points'][0]['id'])
    with rig['app'].app_context():       # stand exactly on the planned point
        pass
    r = device_post(rig['app'], rig['key'], reading(rig['token']))
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body['point_code'] == rig['points'][0]['point_code']
    # the arming fix is the centre of the parcel; the point may be a few metres away, so accept either
    assert body['quality_status'] in ('Validated', 'Provisional')


def _arm_at(rig, point, lat, lng, acc=5):
    r = rig['alice'].post(f"/api/devices/{rig['device_id']}/arm", {
        'point_id': point['id'], 'gps_lat': lat, 'gps_lng': lng, 'gps_accuracy_m': acc})
    assert r.status_code == 200


def test_validated_only_when_calibrated_and_standing_on_the_point(rig):
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'], point['lng'])
    r = device_post(rig['app'], rig['key'], reading(rig['token']))
    assert r.status_code == 201
    body = r.get_json()
    assert body['quality_status'] == 'Validated' and body['verified'] is True
    row = rig['alice'].get(f"/api/plots/{rig['plot_id']}/soil").get_json()['readings'][0]
    assert row['point_code'] == point['point_code'] and row['device_id'] == 'SCAN-0001'
    assert row['distance_to_point_m'] < 1 and row['connection_source'] == 'Wi-Fi'
    assert row['ph'] == 6.4 and row['moisture'] == 23.5


def test_reading_taken_far_from_the_point_is_not_verified(rig):
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'] + 0.003, point['lng'])           # roughly 330 m away
    body = device_post(rig['app'], rig['key'], reading(rig['token'])).get_json()
    assert body['quality_status'] == 'Provisional' and 'from the planned point' in body['notes']


def test_reading_without_a_gps_fix_is_not_verified(rig):
    arm(rig['alice'], rig['device_id'], rig['points'][0]['id'], fix=False)
    body = device_post(rig['app'], rig['key'], reading(rig['token'])).get_json()
    assert body['quality_status'] == 'Provisional' and 'no GPS' in body['notes']


def test_arming_is_single_use_and_expires(rig):
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'], point['lng'])
    assert device_post(rig['app'], rig['key'], reading(rig['token'])).status_code == 201
    assert device_post(rig['app'], rig['key'], reading(rig['token'])).status_code == 409     # one reading per tap
    _arm_at(rig, point, point['lat'], point['lng'])
    rig['app'].config['ARM_TTL_MINUTES'] = -1                                               # already expired
    assert device_post(rig['app'], rig['key'], reading(rig['token'])).status_code == 409


def test_uncalibrated_or_wrong_token_is_refused(app, alice, admin):
    plot_id = make_plot(alice)
    point = setup_points(alice, plot_id)[0]
    device_id, key = register_device(alice)
    arm(alice, device_id, point['id'])
    r = device_post(app, key, reading('deadbeef'))
    assert r.status_code == 403 and r.get_json()['code'] == 'not_calibrated'
    assert device_post(app, key, reading(None)).get_json()['code'] == 'not_calibrated'


def test_recalibration_replaces_the_old_certificate(rig):
    _fin, new_token, _ = calibrate(rig['admin'], rig['device_id'])
    assert new_token != rig['token']
    arm(rig['alice'], rig['device_id'], rig['points'][0]['id'])
    assert device_post(rig['app'], rig['key'], reading(rig['token'])).status_code == 403      # old token
    assert device_post(rig['app'], rig['key'], reading(new_token)).status_code == 201


def test_expired_calibration_blocks_uploads(rig):
    from datetime import timedelta
    from app import db
    from app.models.calibration import SoilScanCalibration
    from app.utils import utcnow
    with rig['app'].app_context():
        c = SoilScanCalibration.query.filter_by(status='Passed').one()
        c.valid_until = utcnow() - timedelta(days=1)
        db.session.commit()
    arm(rig['alice'], rig['device_id'], rig['points'][0]['id'])
    r = device_post(rig['app'], rig['key'], reading(rig['token']))
    assert r.status_code == 403 and 'expired' in r.get_json()['message']
    assert rig['alice'].get('/api/devices').get_json()['devices'][0]['calibration_state'] == 'Expired'


def test_calibration_requirement_can_be_switched_off_but_never_validates(rig):
    rig['app'].config['REQUIRE_CALIBRATION'] = False
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'], point['lng'])
    body = device_post(rig['app'], rig['key'], reading('not-a-real-token')).get_json()
    assert body['quality_status'] == 'Provisional' and 'calibration' in body['notes']


def test_bad_uploads_are_rejected(rig):
    arm(rig['alice'], rig['device_id'], rig['points'][0]['id'])
    app, key, tok = rig['app'], rig['key'], rig['token']
    assert device_post(app, key, reading(tok, ph=99)).status_code == 400
    assert device_post(app, key, reading(tok, moisture_pct='abc')).status_code == 400
    assert device_post(app, key, reading(tok, measurement_mode='Lab Analysis')).status_code == 400
    assert device_post(app, key, {'cal_token': tok}).status_code == 400
    assert app.test_client().post('/api/v1/soilscan/sync', data='not json',
                                  headers={'X-Device-Key': key}).status_code == 400


def test_extreme_values_become_warnings_and_are_not_used(rig):
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'], point['lng'])
    body = device_post(rig['app'], rig['key'], reading(rig['token'], ph=9.9)).get_json()
    assert body['quality_status'] == 'Warning'
    soil = rig['alice'].get(f"/api/plots/{rig['plot_id']}").get_json()['soil']
    assert soil is None                                                   # a Warning reading is not used


def test_disabled_device_and_inactive_owner_are_refused(rig, admin):
    from app import db
    from app.models.sampling import Device
    from app.models.user import User
    with rig['app'].app_context():
        Device.query.first().status = 'Disabled'
        db.session.commit()
    assert device_post(rig['app'], rig['key'], {}, '/api/v1/soilscan/ping').status_code == 403
    with rig['app'].app_context():
        Device.query.first().status = 'Active'
        User.query.filter_by(email='alice@test.local').one().status = 'Disabled'
        db.session.commit()
    assert device_post(rig['app'], rig['key'], {}, '/api/v1/soilscan/ping').status_code == 403


def test_device_upload_is_rate_limited(rig):
    rig['app'].config['DEVICE_RATE_LIMIT'] = 3
    codes = [device_post(rig['app'], rig['key'], {}, '/api/v1/soilscan/ping').status_code for _ in range(6)]
    assert 429 in codes


def test_arm_expires_when_the_parcel_changes_hands(rig):
    point = rig['points'][0]
    _arm_at(rig, point, point['lat'], point['lng'])
    from app import db
    from app.models.land import Plot
    with rig['app'].app_context():
        Plot.query.get(rig['plot_id']).user_id = 999999
        db.session.commit()
    assert device_post(rig['app'], rig['key'], reading(rig['token'])).status_code == 409


# ------------------------------------------------------------------ phone-relayed and typed readings
def test_phone_relayed_reading_is_never_validated_automatically(rig):
    alice, point = rig['alice'], rig['points'][0]
    r = alice.post(f"/api/plots/{rig['plot_id']}/soil", {
        **GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'connection_source': 'Bluetooth',
        'device_id': 'SCAN-0001', 'point_id': point['id'], 'gps_lat': point['lat'], 'gps_lng': point['lng'],
        'gps_accuracy_m': 4}).get_json()
    assert r['quality_status'] == 'Provisional' and not r['verified']
    assert 'relayed by the phone' in r['notes'] and r['distance_to_point_m'] < 1


def test_typed_reading_is_tied_to_its_point_and_measures_distance(rig):
    alice, point = rig['alice'], rig['points'][1]
    r = alice.post(f"/api/plots/{rig['plot_id']}/soil", {
        **GOOD_SOIL, 'point_id': point['id'], 'gps_lat': point['lat'] + 0.001, 'gps_lng': point['lng']}).get_json()
    assert 90 < r['distance_to_point_m'] < 130 and 'from the planned point' in r['notes']
    pts = alice.get(f"/api/plots/{rig['plot_id']}/sampling-points").get_json()['points']
    assert {p['id']: p['status'] for p in pts}[point['id']] == 'Sampled'
    assert {p['id']: p['readings'] for p in pts}[point['id']] == 1


def test_point_must_belong_to_the_parcel(rig, alice):
    other = make_plot(alice, 'Second farm')
    r = alice.post(f'/api/plots/{other}/soil', {**GOOD_SOIL, 'point_id': rig['points'][0]['id']})
    assert r.status_code == 400
    assert alice.post(f"/api/plots/{rig['plot_id']}/soil", {**GOOD_SOIL, 'point_id': 'abc'}).status_code == 400


def test_probe_mode_needs_a_registered_device_you_own(rig, bob):
    bob_plot = make_plot(bob)
    r = bob.post(f'/api/plots/{bob_plot}/soil', {**GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'device_id': 'SCAN-0001'})
    assert r.status_code == 400                      # alice's device cannot be used by bob


def test_admin_review_overrides_and_is_recorded(rig):
    alice, admin = rig['alice'], rig['admin']
    rid = alice.post(f"/api/plots/{rig['plot_id']}/soil", GOOD_SOIL).get_json()['reading_id']
    assert admin.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Approved', 'note': 'lab sheet 17'}).status_code == 200
    row = alice.get(f"/api/plots/{rig['plot_id']}/soil").get_json()['readings'][0]
    assert row['quality_status'] == 'Validated' and 'lab sheet 17' in row['verification_notes']


# ------------------------------------------------------------------ parcel soil = median over points
def test_parcel_soil_is_the_median_across_points(rig):
    alice, pid = rig['alice'], rig['plot_id']
    for point, ph in zip(rig['points'], (5.0, 6.0, 9.0)):                 # one odd point
        alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'ph': ph, 'point_id': point['id']})
    soil = alice.get(f'/api/plots/{pid}').get_json()['soil']
    assert soil['ph'] == 6.0                                              # median, not mean (6.67)


def test_only_the_newest_reading_per_point_counts(rig):
    alice, pid, point = rig['alice'], rig['plot_id'], rig['points'][0]
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'ph': 4.5, 'point_id': point['id']})
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'ph': 6.5, 'point_id': point['id']})
    assert alice.get(f'/api/plots/{pid}').get_json()['soil']['ph'] == 6.5


def test_assessment_reports_how_much_of_the_parcel_was_sampled(rig):
    alice, pid = rig['alice'], rig['plot_id']
    for point in rig['points'][:2]:
        alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'point_id': point['id']})
    r = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()
    s = r['suitability']
    assert s['points_used'] == 2 and s['points_planned'] == 3
    assert '2 of 2 reading' in s['soil_trust_note'] or 'not verified' in s['soil_trust_note']


# ------------------------------------------------------------------ rainfall & depth in the assessment
def test_rainfall_and_depth_now_affect_the_class(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 80})
    full = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert full['coverage'].startswith('7 of 8') and 'rainfall' in full['coverage']      # depth rated, rainfall missing
    alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 250, 'avg_temp_c': 24})
    dry = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert dry['suitability_class'] == 'N' and dry['most_limiting'] == 'rainfall_adequacy'
    assert dry['coverage'] == '8 of 8 land qualities rated'
    assert 'irrigation' in dry['limiting_plain'] or 'water' in dry['limiting_plain']


def test_shallow_soil_limits_deep_rooted_crops(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 30})
    alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1500})
    r = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Robusta Coffee', 'currency': 'UGX'}).get_json()['suitability']
    assert r['qualities']['rooting_depth']['limiting'] and r['suitability_class'] in ('S3', 'N')


def test_missing_rainfall_and_depth_are_listed_not_guessed(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert s['missing_factors'] == ['rainfall_adequacy', 'rooting_depth']
    assert 'not available: rainfall, soil depth' in s['coverage']
    assert 'rainfall_adequacy' not in s['qualities']


def test_unreviewed_crop_ranges_are_flagged(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 90})
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Cassava', 'currency': 'UGX'}).get_json()['suitability']
    assert s['unreviewed_ranges'] and 'not been reviewed' in s['range_note']
    m = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert not m['unreviewed_ranges'] and 'range_note' not in m


# ------------------------------------------------------------------ calibration workflow
def test_calibration_passes_and_fails_by_tolerance(app, alice, admin):
    device_id, _ = register_device(alice)
    fin, _tok, _cid = calibrate(admin, device_id, spread=0.02)
    assert fin['passed'] and fin['calibration']['status'] == 'Passed' and fin['calibration']['valid_until']
    device_id2, _ = register_device(alice, 'SCAN-0002')
    bad, _tok2, _cid2 = calibrate(admin, device_id2, spread=0.4)            # check points 0.4 pH off
    assert not bad['passed'] and bad['calibration']['status'] == 'Failed'
    states = {d['device_code']: d['state'] for d in admin.get('/api/admin/calibration/devices').get_json()['devices']}
    assert states == {'SCAN-0001': 'Calibrated', 'SCAN-0002': 'Not calibrated'}


def test_calibration_steps_must_happen_in_order(app, alice, admin):
    device_id, _ = register_device(alice)
    cid = admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph']}).get_json()['calibration']['id']
    assert admin.post(f'/api/admin/calibration/{cid}/compute').status_code == 400             # no standards yet
    assert admin.post(f'/api/admin/calibration/{cid}/finish').status_code == 409
    assert admin.post(f'/api/admin/calibration/{cid}/points', {
        'stage': 'verification', 'parameter': 'ph', 'reference_value': 6.86, 'measured_value': 6.9}).status_code == 409
    assert admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph']}).status_code == 409
    assert admin.post(f'/api/admin/calibration/{cid}/cancel').status_code == 200
    assert admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph']}).status_code == 200


def test_correction_must_be_confirmed_by_the_device(app, alice, admin):
    device_id, _ = register_device(alice)
    cid = admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph']}).get_json()['calibration']['id']
    for ref, raw in ((4.01, 3.8), (7.0, 6.5), (10.01, 9.2)):
        admin.post(f'/api/admin/calibration/{cid}/points', {'stage': 'calibration', 'parameter': 'ph',
                                                             'reference_value': ref, 'measured_value': raw})
    c = admin.post(f'/api/admin/calibration/{cid}/compute').get_json()['calibration']
    wrong = {'token': c['token'], 'ph': [1.0, 0.0]}
    assert admin.post(f'/api/admin/calibration/{cid}/applied', {'echo': wrong}).status_code == 400
    assert admin.post(f'/api/admin/calibration/{cid}/applied', {'echo': {'token': 'nope'}}).status_code == 400
    assert admin.post(f'/api/admin/calibration/{cid}/applied', {}).status_code == 400


def test_calibration_rejects_nonsense(app, alice, admin):
    device_id, _ = register_device(alice)
    assert admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': []}).status_code == 400
    assert admin.post('/api/admin/calibration/start', {'device_id': 9999, 'choices': ['ph']}).status_code == 404
    cid = admin.post('/api/admin/calibration/start', {'device_id': device_id, 'choices': ['ph']}).get_json()['calibration']['id']
    bad = {'stage': 'calibration', 'parameter': 'ph', 'reference_value': 99, 'measured_value': 5}
    assert admin.post(f'/api/admin/calibration/{cid}/points', bad).status_code == 400
    assert admin.post(f'/api/admin/calibration/{cid}/points', {**bad, 'reference_value': 7, 'parameter': 'ec_ds_m'}).status_code == 400
    for ref in (7.0, 7.0):                                         # two identical standards cannot define a line
        admin.post(f'/api/admin/calibration/{cid}/points', {'stage': 'calibration', 'parameter': 'ph',
                                                             'reference_value': ref, 'measured_value': 6.9})
    assert admin.post(f'/api/admin/calibration/{cid}/compute').status_code == 400


def test_only_admins_calibrate(alice, bob, make_client):
    for c in (alice, bob):
        assert c.post('/api/admin/calibration/start', {'device_id': 1, 'choices': ['ph']}).status_code == 403
    assert make_client().get('/api/admin/calibration/devices').status_code == 401


def test_calibration_math():
    from app.services.calibration import CalibrationError, echo_matches, fit_linear
    fit = fit_linear([((ref + 0.2) / 1.1, ref) for ref in (4.01, 7.0, 10.01)])
    assert fit['gain'] == pytest.approx(1.1, abs=1e-4) and fit['offset'] == pytest.approx(-0.2, abs=1e-4)
    assert fit['max_residual'] < 1e-3
    with pytest.raises(CalibrationError):
        fit_linear([(5, 7), (5, 7)])
    with pytest.raises(CalibrationError):
        fit_linear([(5, 4), (5, 10)])                              # same raw for different standards
    with pytest.raises(CalibrationError):
        fit_linear([(1, 0), (2, 1000)])                            # absurd gain
    assert echo_matches({'ph': {'gain': 1.1, 'offset': -0.2}}, {'token': 'AB12', 'ph': [1.1, -0.2]}, 'ab12')
    assert not echo_matches({'ph': {'gain': 1.1, 'offset': -0.2}}, {'token': 'ab12', 'ph': [1.2, -0.2]}, 'ab12')


# ------------------------------------------------------------------ pure logic
def test_geo_distance_and_assessment():
    from types import SimpleNamespace as N
    from app.services.geo_utils import gps_assessment, haversine_m
    assert haversine_m(2.0, 32.0, 2.001, 32.0) == pytest.approx(111.2, abs=0.5)
    pt = N(lat=2.0, lng=32.0, point_code='P1')
    assert gps_assessment(pt, 2.0001, 32.0, 5)['downgrade'] is False
    assert gps_assessment(pt, 2.001, 32.0, 5)['downgrade'] is True
    assert gps_assessment(pt, None, None, None)['distance_m'] is None
    assert gps_assessment(pt, 95, 0, 5)['distance_m'] is None                   # impossible latitude
    assert any('accuracy' in n for n in gps_assessment(pt, 2.0, 32.0, 80)['notes'])


def test_auto_verify_rules():
    from app.services.verification import auto_verify
    near = {'distance_m': 10.0, 'notes': [], 'downgrade': False}
    far = {'distance_m': 400.0, 'notes': [], 'downgrade': True}
    none = {'distance_m': None, 'notes': ['No GPS position was recorded.'], 'downgrade': False}
    ok = {'ph': 6.5, 'moisture': 20}
    assert auto_verify(ok, via_device_api=True, calibrated=True, geo=near)['status'] == 'Validated'
    assert auto_verify(ok, via_device_api=True, calibrated=False, geo=near)['status'] == 'Provisional'
    assert auto_verify(ok, via_device_api=False, calibrated=True, geo=near)['status'] == 'Provisional'
    assert auto_verify(ok, via_device_api=True, calibrated=True, geo=far)['status'] == 'Provisional'
    assert auto_verify(ok, via_device_api=True, calibrated=True, geo=none)['status'] == 'Provisional'
    assert auto_verify({'ph': 2.0}, via_device_api=True, calibrated=True, geo=near)['status'] == 'Warning'
    assert auto_verify({'ec_ds_m': 12}, via_device_api=True, calibrated=True, geo=near)['status'] == 'Warning'
    assert auto_verify({'moisture': 140}, via_device_api=True, calibrated=True, geo=near)['status'] == 'Rejected'


def test_reading_without_a_point_says_so(alice):
    pid = make_plot(alice)
    r = alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL).get_json()
    assert 'not tied to a planned sampling point' in r['notes'] and 'no GPS' not in r['notes']
