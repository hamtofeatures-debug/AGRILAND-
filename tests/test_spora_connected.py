"""SPORA is connected to the whole AGRILAND journey: it reads the farmer's own data and points to the next screen."""
from conftest import GOOD_SOIL, SQUARE, make_plot


def ask(client, text, **extra):
    r = client.post('/api/spora', dict({'message': text}, **extra))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def views(body):
    return [a['view'] for a in body['actions']]


def test_next_step_follows_the_journey_in_master_order(alice):
    body = ask(alice, 'What is my next step?')
    assert 'no parcel yet' in body['reply'] and views(body) == ['map']

    pid = make_plot(alice, 'Green Valley')
    body = ask(alice, 'What is my next step?')                    # no parcel open in the app: newest one is used
    assert 'Green Valley' in body['reply'] and 'sampling plan' in body['reply'] and views(body) == ['sampling']

    alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5})
    body = ask(alice, 'what next', plot_id=pid)
    assert 'Done for Green Valley: sampling plan' in body['reply']
    assert body['actions'][0]['label'] == 'Record soil readings'

    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    assert views(ask(alice, 'What is my next step?', plot_id=pid)) == ['assess']

    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    assert views(ask(alice, 'What is my next step?', plot_id=pid)) == ['enterprise']

    assert alice.post(f'/api/plots/{pid}/enterprise', {'enterprise_name': 'Maize farm'}).status_code == 200
    body = ask(alice, 'What is my next step?', plot_id=pid)
    assert views(body) == ['passport'] and 'All steps are done' in body['reply']


def test_investment_answer_quotes_the_real_numbers(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    fin = alice.get(f'/api/plots/{pid}/assessments').get_json()['assessments'][0]['finance']
    body = ask(alice, 'What is my ROI and profit?', plot_id=pid)
    assert f"ROI: {round(fin['roi_percent'])}%" in body['reply']
    assert f"{round(fin['total_investment']):,}" in body['reply']
    assert 'investment' in views(body)


def test_without_numbers_it_does_not_invent_any(alice):
    pid = make_plot(alice)
    body = ask(alice, 'What is my ROI?', plot_id=pid)
    assert 'UGX' not in body['reply'] and 'investment' in views(body)


def test_rainfall_of_the_parcel_is_used(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/climate', {'avg_annual_rainfall_mm': 1300})
    body = ask(alice, 'Is there enough rain?', plot_id=pid)
    assert '1,300 mm' in body['reply']


def test_soil_trust_is_explained_honestly(alice):
    pid = make_plot(alice)
    assert 'no soil data' in ask(alice, 'Is my soil data verified?', plot_id=pid)['reply']
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)                        # typed by hand
    assert 'not verified' in ask(alice, 'Is my soil data verified?', plot_id=pid)['reply']


def test_sampling_progress_is_reported(alice):
    pid = make_plot(alice)
    alice.post(f'/api/plots/{pid}/sampling-points/plan', {'count': 5})
    body = ask(alice, 'How many sampling points are done?', plot_id=pid)
    assert '5 points' in body['reply'] and '0 tested' in body['reply'] and '5 still to do' in body['reply']


def test_enterprise_and_passport_questions(alice):
    pid = make_plot(alice)
    assert views(ask(alice, 'Tell me about my enterprise', plot_id=pid))[0] == 'assess'
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    alice.post(f'/api/plots/{pid}/enterprise', {'enterprise_name': 'Maize farm'})
    assert 'Maize farm' in ask(alice, 'Tell me about my enterprise', plot_id=pid)['reply']
    assert views(ask(alice, 'Is my passport ready?', plot_id=pid))[0] == 'passport'


def test_it_only_ever_sees_the_callers_own_parcels(alice, bob):
    pid = make_plot(alice, 'Alice private farm')
    body = ask(bob, 'Where am I?', plot_id=pid)                           # bob names alice's parcel
    assert 'Alice private farm' not in body['reply'] and views(body) == ['map']


def test_every_action_points_at_a_real_screen(alice):
    pid = make_plot(alice)
    for q in ('What is my next step?', 'hi', 'Is my soil good?', 'How is my investment?', 'my passport'):
        for a in ask(alice, q, plot_id=pid)['actions']:
            assert a['view'] in {'home', 'parcel', 'map', 'sampling', 'soil', 'details', 'assess',
                                 'enterprise', 'investment', 'passport', 'reports'}
