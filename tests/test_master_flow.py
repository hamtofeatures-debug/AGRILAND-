"""Screens added from the Master Package (sampling plan, soil details, results, investment, passport)
read their data from these endpoints."""
from conftest import GOOD_SOIL, make_plot


def assessed_plot(client, crop='Maize'):
    pid = make_plot(client)
    client.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    r = client.post(f'/api/plots/{pid}/assess', {'crop': crop, 'currency': 'UGX'})
    assert r.status_code == 200, r.get_json()
    return pid


def test_assessment_history_has_the_factors_and_the_cost_breakdown(alice):
    pid = assessed_plot(alice)
    rows = alice.get(f'/api/plots/{pid}/assessments').get_json()['assessments']
    assert len(rows) == 1
    a = rows[0]
    assert a['crop'] == 'Maize' and a['suitability_class'] in ('S1', 'S2', 'S3', 'N')
    assert {'soil_reaction', 'moisture_availability'} <= set(a['qualities'])
    fin = a['finance']
    assert fin['total_investment'] == fin['land_prep'] + fin['inputs'] + fin['labour'] + fin['equipment'] or \
        abs(fin['total_investment'] - (fin['land_prep'] + fin['inputs'] + fin['labour'] + fin['equipment'])) <= 2
    assert fin['roi_percent'] is not None and fin['projected_revenue'] is not None


def test_assessment_history_is_newest_first(alice):
    pid = assessed_plot(alice, 'Maize')
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Soybeans', 'currency': 'UGX'})
    crops = [a['crop'] for a in alice.get(f'/api/plots/{pid}/assessments').get_json()['assessments']]
    assert crops == ['Soybeans', 'Maize']


def test_assessment_history_is_private_to_the_owner(alice, bob):
    pid = assessed_plot(alice)
    assert bob.get(f'/api/plots/{pid}/assessments').status_code == 404


def test_parcel_screen_gets_the_soil_trust_status(alice):
    pid = make_plot(alice)
    assert alice.get(f'/api/plots/{pid}').get_json()['soil'] is None          # "No data yet"
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    soil = alice.get(f'/api/plots/{pid}').get_json()['soil']
    assert soil['quality_status'] == 'Provisional'                            # typed by hand: not verified
    assert soil['readings_used'] == 1


def test_soil_details_by_hand_may_leave_boxes_empty(alice):
    """The Soil details screen sends null for every empty box; only what was typed is stored."""
    pid = make_plot(alice)
    r = alice.post(f'/api/plots/{pid}/soil', {
        'ph': 6.4, 'moisture': None, 'nitrogen': None, 'phosphorus': 18, 'potassium': None,
        'soil_depth_cm': 90, 'texture': 'loam', 'drainage': None,
        'measurement_mode': 'Manual', 'connection_source': 'Manual'})
    assert r.status_code == 200, r.get_json()
    row = alice.get(f'/api/plots/{pid}/soil').get_json()['readings'][0]
    assert row['ph'] == 6.4 and row['phosphorus'] == 18 and row['soil_depth_cm'] == 90
    assert row['moisture'] is None and row['nitrogen'] is None
    assert row['quality_status'] == 'Provisional'


def test_sub_county_is_saved_with_the_parcel(alice):
    from conftest import SQUARE
    pid = alice.post('/api/plots', {'name': 'Farm', 'geometry': SQUARE, 'subregion': 'Bungatira'}).get_json()['plot_id']
    assert alice.get(f'/api/plots/{pid}').get_json()['subregion'] == 'Bungatira'
