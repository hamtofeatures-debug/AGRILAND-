"""The chronological workflow, in the Master Package's order, computed from real data."""
import re
import pytest
from conftest import GOOD_SOIL, SQUARE, make_plot
from test_climate import power_payload

from app.services import climate as cl
from app.services.financial_engine import recommendation

ORDER = ['Map boundary', 'Sampling plan', 'Soil survey', 'Soil quality check', 'Climate',
         'Suitability', 'Enterprise', 'Investment', 'Passport']
FULL_SOIL = {**GOOD_SOIL, 'soil_depth_cm': 80}


def flow(client, pid):
    return client.get(f'/api/plots/{pid}/workflow').get_json()


def status(client, pid):
    return {s['key']: s['status'] for s in flow(client, pid)['stages']}


@pytest.fixture()
def online(monkeypatch):
    monkeypatch.setattr(cl, 'fetch_power_climatology',
                        lambda lat, lng, http=None: cl.parse_power_response(power_payload()))


# ------------------------------------------------------------------ order
def test_the_nine_steps_are_in_the_masters_order(alice):
    pid = make_plot(alice)
    f = flow(alice, pid)
    assert [s['label'] for s in f['stages']] == ORDER and [s['number'] for s in f['stages']] == list(range(1, 10))
    assert f['total'] == 9 and f['parcel']['id'] == pid


def test_a_new_parcel_starts_at_the_sampling_plan(alice):
    pid = make_plot(alice)
    f = flow(alice, pid)
    st = {s['key']: s['status'] for s in f['stages']}
    assert st['boundary'] == 'done' and st['sampling'] == 'active' and f['next']['key'] == 'sampling'
    assert [k for k, v in st.items() if v == 'active'] == ['sampling']            # exactly one next step
    assert st['suitability'] == 'locked' and st['enterprise'] == 'locked' and st['investment'] == 'locked'
    assert st['passport'] == 'pending'                                             # the passport is never locked


def test_walking_through_every_step_in_order(alice, admin, online):
    pid = make_plot(alice)                                                          # climate already filled from location
    assert status(alice, pid)['climate'] == 'done'
    alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 3})
    s = status(alice, pid)
    assert s['sampling'] == 'done' and s['soil'] == 'active'

    alice.post(f'/api/plots/{pid}/soil', {'ph': 6.0})                               # not enough yet
    f = flow(alice, pid)
    soil = next(x for x in f['stages'] if x['key'] == 'soil')
    assert soil['status'] == 'active' and 'Still needed' in soil['detail'] and 'moisture' in soil['detail']
    assert status(alice, pid)['suitability'] == 'locked'

    alice.post(f'/api/plots/{pid}/soil', FULL_SOIL)
    s = status(alice, pid)
    assert s['soil'] == 'done' and s['qa'] == 'attention'                           # typed values are never auto-verified
    assert flow(alice, pid)['next']['key'] == 'suitability'

    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 200
    s = status(alice, pid)
    assert s['suitability'] == 'done' and s['enterprise'] == 'active' and s['investment'] == 'pending'

    assert alice.post(f'/api/plots/{pid}/enterprise', {}).status_code == 200
    assert status(alice, pid)['investment'] == 'active'

    assert alice.post(f'/api/plots/{pid}/investment', {}).status_code == 200
    f = flow(alice, pid)
    s = {x['key']: x['status'] for x in f['stages']}
    assert s['investment'] == 'done' and s['passport'] == 'done' and f['next'] is None
    assert f['completed'] == 9


def test_climate_step_comes_before_suitability(alice):
    pid = make_plot(alice)                                                          # service offline: climate Not available
    alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 3})
    alice.post(f'/api/plots/{pid}/soil', FULL_SOIL)
    f = flow(alice, pid)
    assert f['next']['key'] == 'climate'                                            # step 5 before step 6
    assert next(s for s in f['stages'] if s['key'] == 'suitability')['status'] == 'pending'   # still allowed: not locked
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 200
    alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1200})
    assert status(alice, pid)['climate'] == 'done'


def test_quality_check_is_done_when_every_reading_is_verified(alice, admin):
    pid = make_plot(alice)
    rid = alice.post(f'/api/plots/{pid}/soil', FULL_SOIL).get_json()['reading_id']
    assert status(alice, pid)['qa'] == 'attention'
    admin.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Approved'})
    s = status(alice, pid)
    assert s['qa'] == 'done'
    qa = next(x for x in flow(alice, pid)['stages'] if x['key'] == 'qa')
    assert 'verified' in qa['detail']


def test_rejected_readings_send_the_parcel_back_to_the_soil_step(alice, admin):
    pid = make_plot(alice)
    rid = alice.post(f'/api/plots/{pid}/soil', FULL_SOIL).get_json()['reading_id']
    assert status(alice, pid)['soil'] == 'done'
    admin.post(f'/api/soil-readings/{rid}/verify', {'decision': 'Rejected'})
    s = status(alice, pid)
    assert s['soil'] == 'pending' and s['qa'] == 'pending' and s['suitability'] == 'locked'


# ------------------------------------------------------------------ the order is enforced where data requires it
def test_later_steps_cannot_run_before_the_suitability_step(alice):
    pid = make_plot(alice)
    assert alice.post(f'/api/plots/{pid}/enterprise', {}).status_code == 422
    r = alice.post(f'/api/plots/{pid}/investment', {})
    assert r.status_code == 422 and r.get_json()['error'] == 'assessment_required'
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'}).status_code == 422


def test_workflow_is_private(alice, bob, make_client):
    pid = make_plot(alice)
    assert bob.get(f'/api/plots/{pid}/workflow').status_code == 404
    assert make_client().get(f'/api/plots/{pid}/workflow').status_code == 401


# ------------------------------------------------------------------ investment (step 8)
def assessed(alice, crop='Maize', soil=FULL_SOIL):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', soil)
    assert alice.post(f'/api/plots/{pid}/assess', {'crop': crop}).status_code == 200
    return pid


def test_investment_uses_the_assessed_crop_and_adds_up(alice):
    pid = assessed(alice)
    inv = alice.post(f'/api/plots/{pid}/investment', {}).get_json()['investment']
    assert inv['crop'] == 'Maize' and inv['currency'] == 'UGX' and inv['suitability_class']
    parts = inv['land_prep_cost'] + inv['inputs_cost'] + inv['labour_cost'] + inv['equipment_cost']
    assert abs(parts - inv['total_investment']) <= 3                                # rounding only
    assert inv['net_profit'] == pytest.approx(inv['projected_revenue'] - inv['total_investment'], abs=3)
    assert inv['recommendation'] in ('Invest', 'Proceed with caution', 'Do not invest')
    assert 'ROI is at least 25%' in inv['rule']


def test_investment_only_for_assessed_crops_and_history_is_kept(alice):
    pid = assessed(alice, 'Maize')
    assert alice.post(f'/api/plots/{pid}/investment', {'crop': 'Cassava'}).status_code == 422     # never assessed
    assert alice.post(f'/api/plots/{pid}/investment', {'crop': 'Moonbeam'}).status_code == 400
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Beans'})
    alice.post(f'/api/plots/{pid}/investment', {'crop': 'Maize'})
    alice.post(f'/api/plots/{pid}/investment', {'crop': 'Beans'})
    crops = [i['crop'] for i in alice.get(f'/api/plots/{pid}/investment').get_json()['investments']]
    assert crops == ['Beans', 'Maize']                                              # newest first
    listed = alice.get(f'/api/plots/{pid}/assessments').get_json()['assessments']
    assert {a['crop'] for a in listed} == {'Maize', 'Beans'}


def test_recommendation_rule_matches_the_master_package():
    assert recommendation(30, 2.5) == ('Invest', 'good')
    assert recommendation(25, 3.0) == ('Invest', 'good')
    assert recommendation(24.9, 2.0) == ('Proceed with caution', 'warn')
    assert recommendation(40, 4.5) == ('Proceed with caution', 'warn')
    assert recommendation(40, None) == ('Proceed with caution', 'warn')
    assert recommendation(0, None) == ('Do not invest', 'bad') and recommendation(-5, None)[0] == 'Do not invest'
    assert recommendation(80, 1.0, 'N') == ('Do not invest', 'bad')                 # not suitable land overrides profit


def test_an_unsuitable_parcel_is_never_recommended(alice):
    pid = assessed(alice, soil={**FULL_SOIL, 'ph': 4.2})                            # very acid
    a = alice.get(f'/api/plots/{pid}/assessments').get_json()['assessments'][0]
    inv = alice.post(f'/api/plots/{pid}/investment', {}).get_json()['investment']
    if a['suitability_class'] == 'N':
        assert inv['recommendation'] == 'Do not invest'


def test_reports_take_roi_from_the_investment_step(alice):
    pid = assessed(alice)
    before = alice.get('/api/reports').get_json()['reports'][0]
    assert before['roi_percent'] is None
    alice.post(f'/api/plots/{pid}/investment', {})
    after = alice.get('/api/reports').get_json()['reports'][0]
    assert after['roi_percent'] is not None and after['recommendation']


def test_passport_shows_investment_and_workflow(alice):
    pid = assessed(alice)
    alice.post(f'/api/plots/{pid}/investment', {})
    j = alice.get(f'/api/plots/{pid}/passport').get_json()
    assert j['investment']['crop'] == 'Maize' and j['assessment']['crop'] == 'Maize'
    assert j['workflow']['total'] == 9 and [s['number'] for s in j['workflow']['stages']] == list(range(1, 10))
    assert alice.get(f'/api/plots/{pid}/passport.pdf').data.startswith(b'%PDF')


# ------------------------------------------------------------------ registration details & codes
def test_parcels_get_readable_unique_codes_and_full_location(alice):
    r1 = alice.post('/api/plots', {'name': 'A', 'geometry': SQUARE, 'region': 'Gulu', 'subregion': 'Bardege',
                                   'parish': 'Layibi', 'village': 'Pece', 'country': 'Uganda'}).get_json()
    r2 = alice.post('/api/plots', {'name': 'B', 'geometry': SQUARE, 'region': 'Gulu'}).get_json()
    assert re.fullmatch(r'P-GULU-[0-9A-F]{4}', r1['parcel_code']) and re.fullmatch(r'AGR-GUL-[0-9A-F]{6}', r1['assessment_ref'])
    assert r1['parcel_code'] != r2['parcel_code']
    p = alice.get(f"/api/plots/{r1['plot_id']}").get_json()
    assert (p['parish'], p['village'], p['subregion']) == ('Layibi', 'Pece', 'Bardege') and p['parcel_code'] == r1['parcel_code']
    listed = alice.get('/api/plots').get_json()
    assert {x['parcel_code'] for x in listed} == {r1['parcel_code'], r2['parcel_code']}


def test_codes_without_a_district_still_work(alice):
    r = alice.post('/api/plots', {'name': 'A', 'geometry': SQUARE}).get_json()
    assert re.fullmatch(r'P-[A-Z]{4}-[0-9A-F]{4}', r['parcel_code'])


# ------------------------------------------------------------------ migration
def test_legacy_finance_moves_to_the_investment_step_and_parcels_get_codes(tmp_path):
    import sqlalchemy as sa
    from flask_migrate import upgrade
    from app import create_app, db
    from config import Config

    class Cfg(Config):
        TESTING = True
        AUTO_MIGRATE = False
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'w.db')
        SECRET_KEY = 'x' * 40
    app = create_app(Cfg)
    with app.app_context():
        with db.engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE plots (id INTEGER PRIMARY KEY, name VARCHAR(150) NOT NULL, region VARCHAR(100), area_ha FLOAT)"))
            conn.execute(sa.text("CREATE TABLE assessments (id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL, crop VARCHAR(80), "
                                 "suitability_class VARCHAR(5), total_investment FLOAT, projected_revenue FLOAT, net_profit FLOAT, "
                                 "roi_percent FLOAT, payback_years FLOAT, created_at DATETIME)"))
            conn.execute(sa.text("INSERT INTO plots (id, name, region) VALUES (1, 'Old A', 'Gulu'), (2, 'Old B', NULL)"))
            conn.execute(sa.text("INSERT INTO assessments (plot_id, crop, suitability_class, total_investment, projected_revenue, net_profit, roi_percent, payback_years) VALUES "
                                 "(1, 'Maize', 'S1', 1000, 1500, 500, 50, 2.0), "
                                 "(1, 'Rice', 'S3', 1000, 1100, 100, 10, 8.0), "
                                 "(1, 'Beans', 'N', 1000, 2000, 1000, 100, 1.0), "
                                 "(2, 'Maize', 'S2', NULL, NULL, NULL, NULL, NULL)"))
        upgrade()
        with db.engine.connect() as conn:
            codes = conn.execute(sa.text("SELECT parcel_code, assessment_ref FROM plots ORDER BY id")).fetchall()
            inv = conn.execute(sa.text("SELECT crop, currency, recommendation FROM investments ORDER BY crop")).fetchall()
        assert re.fullmatch(r'P-GULU-[0-9A-F]{4}', codes[0][0]) and re.fullmatch(r'P-AGRI-[0-9A-F]{4}', codes[1][0])
        assert inv == [('Beans', 'UGX', 'Do not invest'), ('Maize', 'UGX', 'Invest'), ('Rice', 'UGX', 'Proceed with caution')]
