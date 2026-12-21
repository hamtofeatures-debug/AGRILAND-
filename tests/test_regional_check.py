from types import SimpleNamespace

from app.models import AIRecommendation, RegionalCheck
from app.services import regional_check as regional
from conftest import GOOD_SOIL, make_plot


def layer(name, value, unit=''):
    return {'name': name, 'depths': [{'label': '0-5cm', 'unit': unit, 'values': {'mean': value}}]}


def soilgrids_payload():
    return {'properties': {'layers': [
        layer('phh2o', 62), layer('sand', 400), layer('silt', 400), layer('clay', 200),
    ]}}


def test_soilgrids_scaling_and_texture_classifier():
    parsed = regional.parse_soilgrids_response(soilgrids_payload())
    assert parsed['ph'] == 6.2
    assert (parsed['sand'], parsed['silt'], parsed['clay']) == (40, 40, 20)
    assert parsed['texture'] == 'loam'
    for name, values in regional.TEXTURE_REFERENCES.items():
        assert regional.classify_texture(*values) == name


def test_parser_rejects_implausible_values_and_keeps_valid_ones():
    payload = {'properties': {'layers': [layer('phh2o', 999), layer('sand', 400), layer('silt', 400), layer('clay', 200)]}}
    parsed = regional.parse_soilgrids_response(payload)
    assert parsed['ph'] is None and parsed['texture'] == 'loam'
    assert parsed['warnings']


def test_fetch_soilgrids_uses_the_v2_query_contract(app):
    seen = {}

    class Response:
        status_code = 200

        def json(self):
            return soilgrids_payload()

    class HTTP:
        def post(self, url, **kwargs):
            seen.update(url=url, kwargs=kwargs)
            return Response()

    with app.app_context():
        result = regional.fetch_soilgrids(2.0, 32.0, http=HTTP())
    assert result['ph'] == 6.2 and result['texture'] == 'loam'
    assert seen['url'] == regional.SOILGRIDS_URL
    assert seen['kwargs']['json']['lat'] == 2.0 and seen['kwargs']['json']['lon'] == 32.0
    assert 'phh2o' in seen['kwargs']['json']['property']


def test_nutrient_units_are_required_before_comparison():
    payload = {'properties': {'layers': [
        layer('nitrogen', 1, 'cmol/kg'), layer('phos', 20, 'mg/kg'), layer('kcl', 0.2, 'cmol/kg'),
    ]}}
    parsed = regional.parse_soilgrids_response(payload)
    assert parsed['nitrogen'] == 140 and parsed['phosphorus'] == 20 and parsed['potassium'] == 78.2
    unknown = regional.parse_soilgrids_response({'properties': {'layers': [layer('nitrogen', 1)]}})
    assert unknown['nitrogen'] is None and unknown['warnings']


def test_compare_soil_distinguishes_consistent_and_review():
    soil = SimpleNamespace(ph=6.2, texture='loam', nitrogen=None, phosphorus=None, potassium=None)
    consistent = regional.compare_soil(soil, regional.parse_soilgrids_response(soilgrids_payload()))
    assert consistent['verdict'] == 'consistent'
    changed = regional.parse_soilgrids_response(soilgrids_payload())
    changed['ph'] = 8.5
    reviewed = regional.compare_soil(soil, changed)
    assert reviewed['verdict'] == 'review'
    assert reviewed['note'] == regional.REGIONAL_NOTE


def test_regional_api_flow_and_pdf_note(alice, monkeypatch):
    pid = make_plot(alice, 'Regional farm')
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    monkeypatch.setattr(regional, 'fetch_soilgrids', lambda lat, lng, http=None: regional.parse_soilgrids_response(soilgrids_payload()))
    response = alice.post(f'/api/plots/{pid}/regional-check', {})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()['regional_check']
    assert body['verdict'] == 'consistent'
    assert body['note'] == regional.REGIONAL_NOTE
    assert alice.get(f'/api/plots/{pid}/regional-check').get_json()['regional_check']['id'] == body['id']
    passport = alice.get(f'/api/plots/{pid}/passport').get_json()
    assert passport['regional_check']['verdict'] == 'consistent'
    pdf = alice.get(f'/api/plots/{pid}/passport.pdf')
    assert pdf.status_code == 200
    assert b'Regional cross-check' in pdf.data and b'SoilGrids' in pdf.data
    assert b'not SoilScan or laboratory validation' in pdf.data


def test_regional_failure_is_saved_as_unavailable(alice, monkeypatch):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)

    def failed(lat, lng, http=None):
        raise regional.RegionalCheckUnavailable('SoilGrids is offline.')

    monkeypatch.setattr(regional, 'fetch_soilgrids', failed)
    response = alice.post(f'/api/plots/{pid}/regional-check', {})
    assert response.status_code == 200
    body = response.get_json()['regional_check']
    assert body['status'] == 'unavailable' and body['verdict'] == 'inconclusive'
    assert 'offline' in body['summary']


def test_regional_routes_are_owner_scoped(alice, bob, admin):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    assert bob.get(f'/api/plots/{pid}/regional-check').status_code == 404
    assert bob.post(f'/api/plots/{pid}/regional-check', {}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/regional-check', {}).status_code == 404
    assert alice.get(f'/api/plots/{pid}/regional-check').status_code == 200


def test_deleting_plot_removes_regional_and_recommendation_rows(alice, monkeypatch):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    monkeypatch.setattr(regional, 'fetch_soilgrids', lambda lat, lng, http=None: regional.parse_soilgrids_response(soilgrids_payload()))
    alice.post(f'/api/plots/{pid}/regional-check', {})
    alice.post(f'/api/plots/{pid}/recommendations', {})
    assert alice.c.delete(f'/api/plots/{pid}', headers={'X-CSRFToken': alice.token()}).status_code == 200
    with alice.c.application.app_context():
        assert RegionalCheck.query.count() == 0 and AIRecommendation.query.count() == 0
