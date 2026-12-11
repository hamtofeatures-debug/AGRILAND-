"""Climate from the parcel's location (NASA POWER), following the Master Package rules:
real data or 'Not available', always labelled, user-entered values win."""
import pytest
import requests
from conftest import GOOD_SOIL, make_plot

from app.services import climate as cl

REAL_FETCH = cl.fetch_power_climatology      # captured before the offline fixture replaces it

DAILY = [0.9, 1.4, 2.9, 4.6, 4.9, 4.1, 4.3, 5.2, 4.8, 4.4, 2.9, 1.2]        # mm/day per month, roughly Gulu


def power_payload(daily=DAILY, tmean=23.2, tmax=29.8, tmin=17.9, ann=None, fill=None):
    ann = sum(d * n for d, n in zip(daily, cl.DAYS)) / 365.25 if ann is None else ann
    rain = {m: d for m, d in zip(cl.MONTHS, daily)}
    rain['ANN'] = round(ann, 2)
    if fill:
        rain[fill] = -999
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [32.0, 2.0, 1100]},
            'properties': {'parameter': {'PRECTOTCORR': rain, 'T2M': {**{m: tmean for m in cl.MONTHS}, 'ANN': tmean},
                                         'T2M_MAX': {'ANN': tmax}, 'T2M_MIN': {'ANN': tmin}}},
            'header': {'title': 'NASA/POWER Source Native Resolution Climatology Climatologies', 'fill_value': -999}}


class FakeHttp:
    def __init__(self, payload=None, status=200, raises=None, bad_json=False):
        self.payload, self.status, self.raises, self.bad_json, self.calls = payload, status, raises, bad_json, []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append((url, params, timeout))
        if self.raises:
            raise self.raises
        outer = self

        class R:
            status_code = outer.status

            def json(self):
                if outer.bad_json:
                    raise ValueError('not json')
                return outer.payload
        return R()


@pytest.fixture()
def online(monkeypatch):
    """Climate lookup answers with a realistic NASA reply; records the coordinates asked for."""
    asked = []

    def fake(lat, lng, http=None):
        asked.append((lat, lng))
        return cl.parse_power_response(power_payload())
    monkeypatch.setattr(cl, 'fetch_power_climatology', fake)
    return asked


# ------------------------------------------------------------------ parsing / safety checks
def test_parse_converts_mm_per_day_to_annual_mm_and_finds_seasons():
    out = cl.parse_power_response(power_payload())
    assert 1250 < out['avg_annual_rainfall_mm'] < 1450          # about 3.6 mm/day -> ~1300 mm/yr
    assert out['avg_temp_c'] == 23.2 and out['avg_max_temp_c'] == 29.8 and out['avg_min_temp_c'] == 17.9
    assert out['rainy_season_months'].startswith('Mar')          # March onwards is wet, Jan/Feb are not
    assert 'Jan' not in out['rainy_season_months'] and 'Feb' not in out['rainy_season_months']
    assert out['dry_season_months'] in (2, 3)                    # Dec/Jan(/Feb) is the dry spell
    assert len(out['monthly_rain_mm']) == 12


def test_dry_run_counts_across_the_new_year():
    assert cl._longest_dry_run([10] * 2 + [100] * 8 + [10] * 2) == 4          # Nov-Dec + Jan-Feb
    assert cl._longest_dry_run([10] * 12) == 12
    assert cl._longest_dry_run([100] * 12) == 0


@pytest.mark.parametrize('payload', [
    {}, {'properties': {}}, {'properties': {'parameter': {'T2M': {}}}}, 'text',
    power_payload(fill='MAR'),                                                    # -999 = no data
    power_payload(ann=40.0),                                                       # annual disagrees with months (units changed)
    power_payload(daily=[40.0] * 12),                                              # 14,000+ mm: unrealistic
    power_payload(daily=[-1.0] + DAILY[1:]),
    power_payload(tmean=95.0),
])
def test_bad_replies_are_refused_not_guessed(payload):
    with pytest.raises(cl.ClimateUnavailable):
        cl.parse_power_response(payload)


def test_fetch_handles_every_kind_of_failure():
    for http in (FakeHttp(raises=requests.ConnectionError()), FakeHttp(raises=requests.Timeout()),
                 FakeHttp(status=500), FakeHttp(status=429), FakeHttp(bad_json=True)):
        with pytest.raises(cl.ClimateUnavailable):
            REAL_FETCH(2.0, 32.0, http)
    with pytest.raises(cl.ClimateUnavailable):
        REAL_FETCH(None, 32.0, FakeHttp(power_payload()))
    with pytest.raises(cl.ClimateUnavailable):
        REAL_FETCH(95.0, 32.0, FakeHttp(power_payload()))


def test_request_goes_only_to_nasa_with_the_right_parameters():
    http = FakeHttp(power_payload())
    REAL_FETCH(2.76512345, 32.29876543, http)
    url, params, timeout = http.calls[0]
    assert url.startswith('https://power.larc.nasa.gov/')
    assert params['latitude'] == '2.765' and params['longitude'] == '32.299'
    assert params['parameters'] == 'PRECTOTCORR,T2M,T2M_MAX,T2M_MIN' and params['community'] == 'AG'
    assert timeout[0] <= 5 and timeout[1] <= 15


# ------------------------------------------------------------------ saving a parcel
def test_new_parcel_gets_climate_automatically(alice, online):
    pid = make_plot(alice)
    assert online and 1.9 < online[0][0] < 2.1 and 31.9 < online[0][1] < 32.1            # asked for the parcel's centre
    c = alice.get(f'/api/plots/{pid}/climate').get_json()['climate']
    assert 1250 < c['avg_annual_rainfall_mm'] < 1450 and c['avg_temp_c'] == 23.2
    assert c['source'] == cl.SOURCE_POWER and c['automatic'] and c['fetched_at']


def test_save_response_reports_what_happened(alice, online):
    from conftest import SQUARE
    body = alice.post('/api/plots', {'name': 'x', 'geometry': SQUARE}).get_json()
    assert body['climate_status'] == 'filled' and body['climate']['source'] == cl.SOURCE_POWER


def test_parcel_is_saved_even_when_the_climate_service_is_down(alice):
    from conftest import SQUARE
    r = alice.post('/api/plots', {'name': 'x', 'geometry': SQUARE})
    body = r.get_json()
    assert r.status_code == 200 and body['success'] and body['climate_status'] == 'unavailable'
    c = alice.get(f"/api/plots/{body['plot_id']}/climate").get_json()['climate']
    assert c['avg_annual_rainfall_mm'] is None and c['source'] == 'Not available'        # never a made-up number


def test_a_crashing_lookup_never_breaks_saving(alice, monkeypatch):
    from conftest import SQUARE
    monkeypatch.setattr(cl, 'autofill_climate', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom')))
    r = alice.post('/api/plots', {'name': 'x', 'geometry': SQUARE})
    assert r.status_code == 200 and r.get_json()['climate_status'] == 'unavailable'


def test_autofill_can_be_switched_off(app, alice, online):
    app.config['CLIMATE_AUTOFILL'] = False
    pid = make_plot(alice)
    assert not online
    assert alice.get(f'/api/plots/{pid}/climate').get_json()['climate']['avg_annual_rainfall_mm'] is None
    assert alice.post(f'/api/plots/{pid}/climate/auto').status_code == 503


# ------------------------------------------------------------------ user values win
def test_entered_values_are_kept_unless_the_user_asks_to_replace(alice, online):
    pid = make_plot(alice)
    r = alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1500, 'avg_temp_c': 25})
    assert r.get_json()['climate']['source'] == cl.SOURCE_ENTERED
    kept = alice.post(f'/api/plots/{pid}/climate/auto')
    assert kept.status_code == 409 and kept.get_json()['error'] == 'entered_by_user'
    assert alice.get(f'/api/plots/{pid}/climate').get_json()['climate']['avg_annual_rainfall_mm'] == 1500
    replaced = alice.post(f'/api/plots/{pid}/climate/auto', {'overwrite': True})
    assert replaced.status_code == 200 and replaced.get_json()['climate']['source'] == cl.SOURCE_POWER
    assert 1250 < replaced.get_json()['climate']['avg_annual_rainfall_mm'] < 1450


def test_editing_one_value_marks_the_record_mixed_and_drops_stale_derived_values(alice, online):
    pid = make_plot(alice)                                                   # filled from NASA POWER
    c = alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1100}).get_json()['climate']
    assert c['source'] == cl.SOURCE_MIXED and c['avg_annual_rainfall_mm'] == 1100
    assert c['avg_temp_c'] == 23.2                                            # temperature still from the dataset
    assert c['rainy_season_months'] is None and c['dry_season_months'] is None    # derived from the old rainfall
    assert c['avg_max_temp_c'] == 29.8
    both = alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1100, 'avg_temp_c': 22}).get_json()['climate']
    assert both['source'] == cl.SOURCE_ENTERED and both['avg_max_temp_c'] is None


def test_entering_climate_when_nothing_was_fetched(alice):
    pid = make_plot(alice)                                                   # service down -> Not available
    c = alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 900}).get_json()['climate']
    assert c['source'] == cl.SOURCE_ENTERED and c['avg_annual_rainfall_mm'] == 900 and c['avg_temp_c'] is None


def test_climate_input_validation(alice):
    pid = make_plot(alice)
    assert alice.post(f'/api/plots/{pid}/climate', {}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': -5}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 99999}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_temp_c': 'hot'}).status_code == 400
    assert alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 900, 'source': 'NASA POWER'}).get_json()['climate']['source'] == cl.SOURCE_ENTERED


# ------------------------------------------------------------------ explicit refresh
def test_fill_from_location_on_an_existing_parcel(alice, monkeypatch):
    pid = make_plot(alice)                                                   # service was down at save time
    assert alice.get(f'/api/plots/{pid}/climate').get_json()['climate']['avg_annual_rainfall_mm'] is None
    monkeypatch.setattr(cl, 'fetch_power_climatology', lambda lat, lng, http=None: cl.parse_power_response(power_payload()))
    r = alice.post(f'/api/plots/{pid}/climate/auto')
    assert r.status_code == 200 and r.get_json()['status'] == 'filled'


def test_failed_refresh_does_not_erase_earlier_real_values(alice, online, monkeypatch):
    pid = make_plot(alice)
    before = alice.get(f'/api/plots/{pid}/climate').get_json()['climate']['avg_annual_rainfall_mm']
    monkeypatch.setattr(cl, 'fetch_power_climatology', lambda *a, **k: (_ for _ in ()).throw(cl.ClimateUnavailable('down')))
    r = alice.post(f'/api/plots/{pid}/climate/auto')
    assert r.status_code == 503 and r.get_json()['error'] == 'climate_unavailable'
    assert alice.get(f'/api/plots/{pid}/climate').get_json()['climate']['avg_annual_rainfall_mm'] == before


def test_refresh_is_owner_only_and_rate_limited(alice, bob, online):
    pid = make_plot(alice)
    assert bob.post(f'/api/plots/{pid}/climate/auto').status_code == 404
    assert bob.get(f'/api/plots/{pid}/climate').status_code == 404
    codes = [alice.post(f'/api/plots/{pid}/climate/auto', {'overwrite': True}).status_code for _ in range(25)]
    assert 429 in codes


# ------------------------------------------------------------------ assessment & passport
def test_assessment_uses_the_automatic_rainfall_and_says_where_it_came_from(alice, online):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 80})
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert s['coverage'].startswith('8 of 8') and 'rainfall_adequacy' in s['qualities']
    assert s['climate']['source'] == cl.SOURCE_POWER and 'regional' in s['climate_note']


def test_assessment_looks_up_climate_once_if_it_is_still_missing(alice, monkeypatch):
    pid = make_plot(alice)                                                   # down at save time
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 80})
    calls = []

    def flaky(lat, lng, http=None):
        calls.append(1)
        return cl.parse_power_response(power_payload())
    monkeypatch.setattr(cl, 'fetch_power_climatology', flaky)
    # the failed attempt at save time was moments ago, so the retry window has not passed yet
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert not calls and 'not available: rainfall' in s['coverage']
    from datetime import timedelta
    from app import db
    from app.models.sampling import ClimateData
    from app.utils import utcnow
    with alice.c.application.app_context():
        ClimateData.query.one().checked_at = utcnow() - timedelta(hours=7)
        db.session.commit()
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert len(calls) == 1 and s['coverage'].startswith('8 of 8')


def test_assessment_never_overwrites_entered_climate(alice, online):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 250})
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 80})
    s = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'}).get_json()['suitability']
    assert s['climate']['avg_annual_rainfall_mm'] == 250 and s['suitability_class'] == 'N'
    assert 'climate_note' not in s


def test_passport_shows_climate_with_its_source(alice, online):
    pid = make_plot(alice)
    j = alice.get(f'/api/plots/{pid}/passport').get_json()
    assert j['climate']['source'] == cl.SOURCE_POWER and j['climate']['avg_annual_rainfall_mm']
    assert alice.get(f'/api/plots/{pid}/passport.pdf').data.startswith(b'%PDF')


def test_legacy_climate_rows_are_relabelled_honestly(tmp_path):
    import sqlalchemy as sa
    from flask_migrate import upgrade
    from app import create_app, db
    from config import Config

    class Cfg(Config):
        TESTING = True
        AUTO_MIGRATE = False
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'c.db')
        SECRET_KEY = 'x' * 40
    app = create_app(Cfg)
    with app.app_context():
        with db.engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE climate_data (id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL, "
                                 "avg_annual_rainfall_mm FLOAT, avg_temp_c FLOAT, source VARCHAR(80), updated_at DATETIME)"))
            conn.execute(sa.text("INSERT INTO climate_data (plot_id, avg_annual_rainfall_mm, source) VALUES "
                                 "(1, 1400, 'User / local knowledge'), (2, NULL, 'User / local knowledge')"))
        upgrade()
        with db.engine.connect() as conn:
            rows = conn.execute(sa.text("SELECT plot_id, source FROM climate_data ORDER BY plot_id")).fetchall()
        assert rows == [(1, 'Entered by user'), (2, 'Not available')]
        assert 'fetched_at' in {c['name'] for c in sa.inspect(db.engine).get_columns('climate_data')}
