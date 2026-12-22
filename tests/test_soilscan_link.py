"""SoilScan connected by Bluetooth / USB: link check after connecting, and readings relayed by the phone."""
from conftest import GOOD_SOIL, make_plot
from test_devices import calibrate, register_device, rig, setup_points  # noqa: F401  (rig is a fixture)


def link(client, code, token):
    return client.post('/api/devices/link-check', {'device_code': code, 'token': token}).get_json()


def relay(rig, point, token='__good__', source='Bluetooth', **over):
    body = {**GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'connection_source': source,
            'device_id': 'SCAN-0001', 'calibration_token': rig['token'] if token == '__good__' else token,
            'point_id': point['id'], 'gps_lat': point['lat'], 'gps_lng': point['lng'], 'gps_accuracy_m': 4}
    body.update(over)
    return rig['alice'].post(f"/api/plots/{rig['plot_id']}/soil", body)


# ------------------------------------------------------------------ link check right after connecting
def test_link_check_accepts_a_registered_calibrated_device(rig):
    r = link(rig['alice'], 'scan-0001', rig['token'])                 # serial is matched case-insensitively
    assert r['registered'] and r['yours'] and r['calibration']['ok'] and r['calibration']['valid_until']
    assert r['device']['calibration_state'] == 'Calibrated' and r['relay_verification'] is True


def test_link_check_flags_unregistered_foreign_and_uncalibrated_devices(rig, bob):
    assert link(rig['alice'], 'SCAN-9999', 'abcd')['registered'] is False
    other = link(bob, 'SCAN-0001', rig['token'])
    assert other['registered'] and other['yours'] is False and 'another account' in other['message']
    assert 'device' not in other                                      # nothing about someone else's device leaks
    wrong = link(rig['alice'], 'SCAN-0001', 'deadbeef')
    assert wrong['yours'] and wrong['calibration']['ok'] is False and 'not a certified one' in wrong['calibration']['reason']
    none = link(rig['alice'], 'SCAN-0001', '')
    assert none['calibration']['ok'] is False and 'reports no calibration' in none['calibration']['reason']


def test_admin_can_link_check_any_device_for_calibration(rig):
    assert link(rig['admin'], 'SCAN-0001', rig['token'])['yours'] is True


# ------------------------------------------------------------------ readings relayed by the phone
def test_calibrated_relayed_reading_at_the_point_is_verified(rig):
    r = relay(rig, rig['points'][0]).get_json()
    assert r['quality_status'] == 'Validated' and r['verified']
    assert 'Relayed from the SoilScan over Bluetooth' in r['notes']


def test_usb_relay_works_the_same(rig):
    assert relay(rig, rig['points'][0], source='USB').get_json()['verified']


def test_strict_switch_keeps_relayed_readings_unverified(rig):
    rig['app'].config['SOILSCAN_RELAY_VERIFY'] = False
    r = relay(rig, rig['points'][0]).get_json()
    assert r['quality_status'] == 'Provisional' and 'relayed by the phone' in r['notes']


def test_relayed_reading_far_from_the_point_is_not_verified(rig):
    p = rig['points'][0]
    r = relay(rig, p, gps_lat=p['lat'] + 0.001).get_json()
    assert r['quality_status'] == 'Provisional' and 'from the planned point' in r['notes']


def test_readings_from_an_uncalibrated_or_wrong_token_device_are_refused(rig):
    p = rig['points'][0]
    bad = relay(rig, p, token='deadbeef')
    assert bad.status_code == 422 and bad.get_json()['error'] == 'device_not_calibrated'
    assert relay(rig, p, token='').status_code == 200                 # no token at all: the old unverified path
    assert 'not verified' in relay(rig, p, token='').get_json()['notes'].lower()


def test_expired_calibration_is_refused(rig):
    from app import db
    from app.models.calibration import SoilScanCalibration
    from app.utils import utcnow
    from datetime import timedelta
    with rig['app'].app_context():
        for c in SoilScanCalibration.query.all():
            c.valid_until = utcnow() - timedelta(days=1)
        db.session.commit()
    r = relay(rig, rig['points'][0])
    assert r.status_code == 422 and 'expired' in r.get_json()['message']


def test_someone_elses_device_cannot_be_used(rig, bob):
    p = rig['points'][0]
    r = bob.post(f"/api/plots/{make_plot(bob)}/soil", {
        **GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'connection_source': 'Bluetooth',
        'device_id': 'SCAN-0001', 'calibration_token': rig['token']})
    assert r.status_code == 400 and r.get_json()['error'] == 'device_required'


def test_a_token_on_a_typed_reading_does_not_make_it_verifiable(rig):
    p = rig['points'][0]
    r = relay(rig, p, source='Manual', measurement_mode='Manual').get_json()
    assert not r['verified'] and r['quality_status'] == 'Provisional'


# ------------------------------------------------------------------ alerts
def test_calibration_alerts_for_the_farmers_own_devices(app, alice, admin):
    did, _key = register_device(alice)
    alerts = alice.get('/api/alerts').get_json()['alerts']
    assert any('has not been calibrated' in a['text'] for a in alerts)
    calibrate(admin, did, valid_days=2)
    alerts = alice.get('/api/alerts').get_json()['alerts']
    assert any('expires in' in a['text'] for a in alerts)


# ------------------------------------------------------------------ offline client timestamps
def test_client_recorded_at_sets_the_reading_time(rig):
    from datetime import datetime
    from app.models import SoilReading
    r = relay(rig, rig['points'][0], client_recorded_at='2026-12-20T08:30:00Z')
    assert r.status_code == 200
    with rig['app'].app_context():
        reading = SoilReading.query.order_by(SoilReading.id.desc()).first()
        assert reading.recorded_at == datetime(2026, 12, 20, 8, 30)


def test_invalid_or_future_client_timestamps_fall_back_to_server_time(rig):
    from app.models import SoilReading
    from app.utils import utcnow
    before = utcnow()
    for bad in ('not-a-date', '2999-01-01T00:00:00Z', ''):
        r = relay(rig, rig['points'][0], client_recorded_at=bad)
        assert r.status_code == 200
        with rig['app'].app_context():
            reading = SoilReading.query.order_by(SoilReading.id.desc()).first()
            assert reading.recorded_at >= before
            assert reading.recorded_at.year < 2999
