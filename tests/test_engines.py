from app.security import missing_soil_inputs, validate_geojson_polygon, validate_soil_payload
from app.services.area_calculator import calculate_polygon_metrics
from app.services.financial_engine import calculate_investment
from app.services.suitability_engine import evaluate_suitability


class Soil:
    def __init__(self, **kw):
        defaults = dict(ph=6.2, nitrogen=28, phosphorus=22, potassium=110, moisture=24,
                        organic_matter=3.5, texture='loam', drainage='Well Drained')
        defaults.update(kw)
        self.__dict__.update(defaults)


def test_polygon_area_roughly_one_ha():
    ring = [[32.0, 2.0], [32.0009, 2.0], [32.0009, 2.0009], [32.0, 2.0009]]
    m = calculate_polygon_metrics(ring)
    assert 0.5 < m['hectares'] < 2.0


def test_good_soil_is_suitable_for_maize():
    res = evaluate_suitability('Maize', Soil())
    assert res['suitability_class'] in ('S1', 'S2')


def test_most_limiting_quality_sets_the_class():
    res = evaluate_suitability('Maize', Soil(ph=4.0))   # everything else is good
    assert res['suitability_class'] in ('S3', 'N')
    assert res['most_limiting'] == 'soil_reaction'


def test_no_soil_gives_no_class():
    res = evaluate_suitability('Maize', None)
    assert res['suitability_class'] is None and res['insufficient_data']


def test_missing_inputs_detected():
    assert 'pH' in missing_soil_inputs(Soil(ph=None))
    assert 'texture' in missing_soil_inputs(Soil(texture=None))
    assert missing_soil_inputs(Soil(nitrogen=None, phosphorus=None))
    assert missing_soil_inputs(Soil()) == []


def test_financials_scale_with_area_and_class():
    one = calculate_investment('Maize', 1, 'S1', 'UGX')
    two = calculate_investment('Maize', 2, 'S1', 'UGX')
    worse = calculate_investment('Maize', 1, 'S3', 'UGX')
    assert two['total_investment'] == pytest.approx(2 * one['total_investment'])
    assert worse['projected_revenue'] < one['projected_revenue']


def test_soil_validation_ranges_and_zero():
    assert validate_soil_payload({'ph': 99})[0] is False
    assert validate_soil_payload({'moisture': 'abc'})[0] is False
    assert validate_soil_payload({'nitrogen': float('nan')})[0] is False
    ok, cleaned = validate_soil_payload({'nitrogen': 0, 'moisture': 0})
    assert ok and cleaned['nitrogen'] == 0 and cleaned['moisture'] == 0   # zero is a real value


def test_soil_validation_whitelists():
    assert validate_soil_payload({'texture': 'moon dust'})[0] is False
    ok, cleaned = validate_soil_payload({'texture': 'Clay Loam', 'drainage': 'poorly drained'})
    assert ok and cleaned['texture'] == 'clay loam' and cleaned['drainage'] == 'Poorly Drained'


def test_geojson_validation():
    assert validate_geojson_polygon({'type': 'Point', 'coordinates': [1, 2]})[0] is False
    assert validate_geojson_polygon({'type': 'Polygon', 'coordinates': [[[0, 0], [1, 1]]]})[0] is False
    assert validate_geojson_polygon({'type': 'Polygon', 'coordinates': [[[0, 0], [0, 200], [1, 1]]]})[0] is False
    ok, geom = validate_geojson_polygon({'type': 'Polygon', 'coordinates': [[[0, 0], [0, 1], [1, 1]]]})
    assert ok and geom['coordinates'][0][0] == geom['coordinates'][0][-1]   # ring gets closed
    too_big = {'type': 'Polygon', 'coordinates': [[[i / 1000, 0] for i in range(600)]]}
    assert validate_geojson_polygon(too_big, max_points=500)[0] is False


import pytest  # noqa: E402  (used above)
