"""Deleting a parcel removes it together with everything that belongs to it."""
import io

from app import db
from app.models import Assessment, Plot, SoilReading
from app.models.chat import ChatSession
from app.models.enterprise import EnterprisePlan
from app.models.sampling import ClimateData, SamplingPoint
from conftest import GOOD_SOIL, make_plot


def full_plot(client, name='Doomed'):
    pid = make_plot(client, name)
    client.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5})
    client.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    client.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1300})
    client.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    client.post(f'/api/plots/{pid}/enterprise', {'enterprise_name': 'Maize farm'})
    return pid


def counts(app, pid):
    with app.app_context():
        return {
            'plot': Plot.query.filter_by(id=pid).count(),
            'readings': SoilReading.query.filter_by(plot_id=pid).count(),
            'assessments': Assessment.query.filter_by(plot_id=pid).count(),
            'enterprise': EnterprisePlan.query.filter_by(plot_id=pid).count(),
            'climate': ClimateData.query.filter_by(plot_id=pid).count(),
            'points': SamplingPoint.query.filter_by(plot_id=pid).count(),
        }


def test_deleting_removes_the_parcel_and_all_its_data(alice, app):
    pid = full_plot(alice)
    before = counts(app, pid)
    assert all(v >= 1 for v in before.values()), before
    r = alice.post(f'/api/plots/{pid}', method='delete')
    assert r.status_code == 200 and r.get_json()['success']
    assert r.get_json()['deleted']['sampling_points'] == 5
    assert all(v == 0 for v in counts(app, pid).values())
    assert alice.get(f'/api/plots/{pid}').status_code == 404
    assert pid not in [p['id'] for p in alice.get('/api/plots').get_json()]


def test_other_parcels_are_untouched(alice, app):
    keep = full_plot(alice, 'Keep me')
    gone = full_plot(alice, 'Delete me')
    alice.post(f'/api/plots/{gone}', method='delete')
    after = counts(app, keep)
    assert all(v >= 1 for v in after.values()), after


def test_only_the_owner_can_delete(alice, bob, admin, app):
    pid = full_plot(alice)
    assert bob.post(f'/api/plots/{pid}', method='delete').status_code == 404
    assert admin.post(f'/api/plots/{pid}', method='delete').status_code == 403      # admins read, never delete
    assert counts(app, pid)['plot'] == 1


def test_deleting_twice_is_a_clean_404(alice):
    pid = make_plot(alice)
    assert alice.post(f'/api/plots/{pid}', method='delete').status_code == 200
    assert alice.post(f'/api/plots/{pid}', method='delete').status_code == 404


def test_spora_chats_survive_and_forget_the_parcel(alice, app):
    pid = full_plot(alice)
    alice.post('/api/spora', {'message': 'Is my soil good?', 'plot_id': pid})
    alice.post(f'/api/plots/{pid}', method='delete')
    with app.app_context():
        chats = ChatSession.query.all()
        assert len(chats) == 1 and chats[0].plot_id is None


def test_spora_falls_back_to_the_next_parcel_after_a_delete(alice):
    keep = make_plot(alice, 'Second farm')
    gone = make_plot(alice, 'Newest farm')
    alice.post(f'/api/plots/{gone}', method='delete')
    body = alice.post('/api/spora', {'message': 'hi', 'plot_id': gone}).get_json()    # stale id from an old screen
    assert 'Second farm' in body['reply'] or body['actions']
