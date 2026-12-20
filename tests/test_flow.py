import pytest
from conftest import GOOD_SOIL, SQUARE, make_plot


def test_plot_metrics_are_computed_by_the_server(alice):
    r = alice.post('/api/plots', {'name': 'Liar', 'geometry': SQUARE, 'area_ha': 99999, 'perimeter_m': 1})
    assert r.status_code == 200
    assert 0.5 < r.get_json()['area_ha'] < 2.0


@pytest.mark.parametrize('geom', [None, {'type': 'Point', 'coordinates': [0, 0]},
                                  {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 1], [0, 0]]]}])
def test_bad_geometry_rejected(alice, geom):
    assert alice.post('/api/plots', {'name': 'x', 'geometry': geom}).status_code == 400


def test_soil_zero_values_are_kept(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'nitrogen': 0, 'moisture': 0})
    row = alice.get(f'/api/plots/{pid}/soil').get_json()['readings'][0]
    assert row['nitrogen'] == 0 and row['moisture'] == 0


def test_bad_soil_rejected(alice):
    pid = make_plot(alice)
    for bad in ({'ph': 15}, {'moisture': 250}, {'texture': 'rock'}, {'measurement_mode': 'Magic'}):
        assert alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, **bad}).status_code == 400, bad


def test_users_cannot_self_validate_readings(alice, admin):
    pid = make_plot(alice)
    r = alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'measurement_mode': 'Lab Analysis',
                                              'quality_status': 'Validated', 'is_lab_verified': True})
    assert r.get_json()['quality_status'] == 'Provisional'
    rid = r.get_json()['reading_id']
    assert alice.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Approved'}).status_code == 403
    assert admin.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Approved'}).get_json()['quality_status'] == 'Validated'


def test_direct_probe_needs_a_registered_device(alice):
    pid = make_plot(alice)
    probe = {**GOOD_SOIL, 'measurement_mode': 'Direct Probe', 'device_id': 'SCAN-0001'}
    assert alice.post(f'/api/plots/{pid}/soil', probe).status_code == 400
    alice.post('/api/devices', {'device_code': 'SCAN-0001'})
    r = alice.post(f'/api/plots/{pid}/soil', probe)
    assert r.status_code == 200
    row = alice.get(f'/api/plots/{pid}/soil').get_json()['readings'][0]
    assert row['device_id'] == 'SCAN-0001'


def test_manual_reading_has_no_fake_device(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    row = alice.get(f'/api/plots/{pid}/soil').get_json()['readings'][0]
    assert row['device_id'] is None and row['source'] == 'Manual'


def test_demo_endpoint_is_gone(alice):
    assert alice.post('/api/soilscan/simulate', {}).status_code in (404, 405)


def test_assess_needs_enough_soil_data(alice):
    pid = make_plot(alice)
    r = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'})
    assert r.status_code == 422 and r.get_json()['error'] == 'insufficient_data'
    alice.post(f'/api/plots/{pid}/soil', {'ph': 6.0})
    r = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'})
    assert r.status_code == 422 and 'moisture' in r.get_json()['message']


def test_rejected_readings_are_ignored(alice, admin):
    pid = make_plot(alice)
    rid = alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL).get_json()['reading_id']
    admin.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Rejected'})
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 422


def test_full_assessment_flow(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    r = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    body = r.get_json()
    assert r.status_code == 200 and body['suitability']['suitability_class'] in ('S1', 'S2', 'S3', 'N')
    assert 'Indicative' in body['finance']['disclaimer']
    assert body['suitability']['soil_quality_status'] == 'Provisional'
    assert alice.post(f'/api/plots/{pid}/enterprise', {'enterprise_type': 'Crop Production'}).status_code == 200


def test_assess_validates_crop_and_currency(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Unobtainium'}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'XXX'}).status_code == 400


def test_enterprise_requires_assessment(alice):
    pid = make_plot(alice)
    assert alice.post(f'/api/plots/{pid}/enterprise', {}).status_code == 422


def test_passport_pdf(app, alice):
    app.config['APP_BASE_URL'] = 'https://agriland.example/'
    created = alice.post('/api/plots', {
        'name': 'A very long parcel name ' * 6, 'owner_name': 'Secret Owner',
        'country': 'Secret Country', 'geometry': SQUARE,
    })
    assert created.status_code == 200
    pid = created.get_json()['plot_id']
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'ph': 4.0, 'moisture': 14})
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Rice', 'currency': 'UGX'})
    alice.post(f'/api/plots/{pid}/enterprise', {
        'enterprise_type': 'Crop Production', 'enterprise_name': 'Commercial Maize Enterprise',
        'production_system': 'Smallholder Rainfed', 'feasibility_score': 40,
        'input_requirements': 'Secret inputs', 'labour_requirements': 'Secret labour',
        'infrastructure_requirements': 'Secret infrastructure', 'notes': 'Secret notes',
    })
    passport = alice.get(f'/api/plots/{pid}/passport').get_json()
    assert passport['app_url'] == 'https://agriland.example/'
    assert {row['crop'] for row in passport['assessments']} == {'Maize', 'Rice'}
    r = alice.get(f'/api/plots/{pid}/passport.pdf')
    assert r.status_code == 200 and r.data.startswith(b'%PDF')
    assert b'AGRILAND' in r.data and b'LAND PASSPORT' in r.data
    assert b'AGRILAND Land Investment Passport' in r.data
    assert b'Land Investment Passport' in r.data
    assert b'Parcel map' in r.data and b'Reference latitude' in r.data
    assert b'2.00045' in r.data and b'32.00045' in r.data
    assert b'Maize' in r.data and b'Rice' in r.data
    assert b'Soil reaction' in r.data and b'Limiting pH' in r.data
    assert b'Projected ROI comparison' in r.data and b'Key notes for review' in r.data
    assert b'Marginal' in r.data and b'10-14' in r.data and b'Low feasibility' in r.data
    assert b'Smart Farming for a Prosperous Uganda' in r.data
    assert b'Secret Owner' not in r.data and b'Secret Country' not in r.data
    assert b'Secret inputs' not in r.data and b'Secret labour' not in r.data
    assert b'Secret infrastructure' not in r.data and b'Secret notes' not in r.data
    assert b'https://agriland.example/' in r.data
    assert b'/passport.pdf' not in r.data


def test_crop_comparison_uses_distinct_suitability_colors():
    from types import SimpleNamespace
    from app.services.report_service import GREEN_100, RED_BG, _crop_comparison

    rows = [
        SimpleNamespace(crop='Maize', suitability_class='S1', score=90,
                        total_investment=1000, currency='UGX', roi_percent=20),
        SimpleNamespace(crop='Rice', suitability_class='N', score=20,
                        total_investment=2000, currency='UGX', roi_percent=-5),
    ]
    table = _crop_comparison(rows)
    backgrounds = [command for command in table._bkgrndcmds if command[0] == 'BACKGROUND']
    assert backgrounds[1][3] == GREEN_100
    assert backgrounds[2][3] == RED_BG


def test_parcel_map_handles_missing_geometry():
    from types import SimpleNamespace
    from app.services.report_service import build_passport_pdf

    plot = SimpleNamespace(name='No map', geometry=None, center_lat=None, center_lng=None,
                           area_ha=1, perimeter_m=100)
    data = build_passport_pdf(plot, None, None, assessments=[]).getvalue()
    assert b'Map not available' in data and b'Coordinates not recorded' in data


def test_qr_stamp_has_matrix_and_passport_text():
    from unittest.mock import Mock
    from app.services.report_service import draw_qr_stamp

    canvas = Mock()
    draw_qr_stamp(canvas, 0, 0, width=110, height=54)
    assert canvas.rect.call_count >= 10
    assert canvas.drawCentredString.call_count == 2
    outer = canvas.rect.call_args_list[0].args
    assert outer[2] > outer[3]


def test_app_qr_has_center_logo(monkeypatch):
    from unittest.mock import Mock
    import app.services.report_service as report

    logo = Mock()
    monkeypatch.setattr(report, 'draw_agriland_logo', logo)
    monkeypatch.setattr(report.renderPDF, 'draw', lambda *args: None)
    flowable = report.QRFlowable('https://agriland.example/', size=80)
    flowable.canv = Mock()
    flowable.draw()
    assert logo.call_count == 1


def test_limiting_factor_falls_back_to_stored_qualities():
    import json
    from types import SimpleNamespace
    from app.services.report_service import _limiting_factor

    row = SimpleNamespace(
        report_json='{}',
        limiting_qualities=json.dumps({'soil_reaction': {
            'rating': 4, 'limiting': True, 'note': 'Limiting pH (4.0)',
        }}),
    )
    assert _limiting_factor(row) == 'Soil reaction: Limiting pH (4.0)'


def test_public_app_url_is_normalized_and_validated(app):
    client = app.test_client()
    app.config['APP_BASE_URL'] = 'https://agriland.example/agriland?old=1#top'
    assert client.get('/api/config').get_json()['app_url'] == 'https://agriland.example/agriland/'
    app.config['APP_BASE_URL'] = 'not-a-url'
    response = client.get('/api/config', base_url='https://request.example/')
    assert response.get_json()['app_url'] == 'https://request.example/'


def test_sampling_and_climate_validation(alice):
    pid = make_plot(alice)
    assert alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5}).status_code == 200
    assert alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 500}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': -5}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1400, 'avg_temp_c': 24}).status_code == 200


def test_timestamps_are_not_frozen_at_import(app):
    import time
    from app import db
    from app.models.land import Plot
    with app.app_context():
        a = Plot(name='a', area_ha=1)
        db.session.add(a)
        db.session.commit()
        time.sleep(0.05)
        b = Plot(name='b', area_ha=1)
        db.session.add(b)
        db.session.commit()
        assert b.created_at > a.created_at


def test_plot_limit(app, alice):
    app.config['MAX_PLOTS_PER_USER'] = 2
    make_plot(alice); make_plot(alice)
    assert alice.post('/api/plots', {'name': 'x', 'geometry': SQUARE}).status_code == 400
