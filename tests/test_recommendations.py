from app.services import spora_llm
from conftest import GOOD_SOIL, make_plot


def assessment(alice, name='Farm'):
    pid = make_plot(alice, name)
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    response = alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    assert response.status_code == 200
    return pid, response.get_json()['assessment_id']


def test_without_ai_uses_builtin_and_caches(alice):
    pid, assessment_id = assessment(alice)
    first = alice.post(f'/api/plots/{pid}/recommendations', {})
    assert first.status_code == 200, first.get_json()
    body = first.get_json()
    assert body['cached'] is False
    assert body['recommendation']['source'] == 'built-in'
    assert body['recommendation']['provider'] is None
    assert 'extension officer' in body['recommendation']['body']
    second = alice.post(f'/api/plots/{pid}/recommendations', {})
    assert second.get_json()['cached'] is True
    assert second.get_json()['recommendation']['id'] == body['recommendation']['id']
    assert alice.get(f'/api/plots/{pid}/recommendations').get_json()['recommendation']['id'] == body['recommendation']['id']


def test_ai_recommendation_uses_provider_and_safe_context(alice, app, monkeypatch):
    pid, assessment_id = assessment(alice, 'Secret farm name')
    app.config['GEMINI_API_KEY'] = 'test-key'
    seen = {}

    def fake_generate(message, history, context):
        seen.update(message=message, history=history, context=context)
        return {'reply': 'AI guidance: mulch and confirm moisture.', 'provider': 'gemini'}

    monkeypatch.setattr(spora_llm, 'generate', fake_generate)
    response = alice.post(f'/api/plots/{pid}/recommendations', {})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()['recommendation']
    assert body['source'] == 'ai' and body['provider'] == 'gemini'
    assert body['ai_label'] == 'AI · Gemini'
    assert 'Secret farm name' not in seen['message']
    assert 'center_lat' not in seen['context']['plot'] and 'center_lng' not in seen['context']['plot']
    assert 'name' not in seen['context']['plot']
    assert 'region' not in seen['context']['plot'] and 'country' not in seen['context']['plot']
    assert 'Secret farm name' not in spora_llm.build_farm_block(seen['context'])
    assert seen['history'] == []


def test_provider_failure_falls_back_without_leaking_error(alice, app, monkeypatch):
    pid, _ = assessment(alice)
    app.config['GEMINI_API_KEY'] = 'test-key'

    def failed(message, history, context):
        raise spora_llm.AIUnavailable('private provider failure')

    monkeypatch.setattr(spora_llm, 'generate', failed)
    response = alice.post(f'/api/plots/{pid}/recommendations', {})
    body = response.get_json()
    assert response.status_code == 200
    assert body['recommendation']['source'] == 'built-in'
    assert body['fallback_reason'] == 'unavailable'
    assert 'private provider failure' not in str(body)


def test_daily_limit_falls_back_and_cache_does_not_consume_quota(alice, app, monkeypatch):
    pid, _ = assessment(alice)
    app.config.update(GEMINI_API_KEY='test-key', RECOMMENDATION_AI_DAILY_LIMIT=1)
    calls = []

    def fake_generate(message, history, context):
        calls.append(message)
        return {'reply': 'AI advice', 'provider': 'gemini'}

    monkeypatch.setattr(spora_llm, 'generate', fake_generate)
    first = alice.post(f'/api/plots/{pid}/recommendations', {}).get_json()
    cached = alice.post(f'/api/plots/{pid}/recommendations', {}).get_json()
    assert first['recommendation']['source'] == 'ai' and cached['cached'] is True
    assert len(calls) == 1
    limited = alice.post(f'/api/plots/{pid}/recommendations', {'refresh': True}).get_json()
    assert limited['recommendation']['source'] == 'built-in'
    assert limited['fallback_reason'] == 'daily_limit'
    assert len(calls) == 1


def test_recommendation_routes_are_owner_scoped(alice, bob, admin):
    pid, _ = assessment(alice)
    assert bob.get(f'/api/plots/{pid}/recommendations').status_code == 404
    assert bob.post(f'/api/plots/{pid}/recommendations', {}).status_code == 404
    assert admin.post(f'/api/plots/{pid}/recommendations', {}).status_code == 404
    assert alice.post(f'/api/plots/{pid}/recommendations', {}).status_code == 200


def test_pdf_labels_builtin_and_ai_recommendations(alice, app, monkeypatch):
    pid, _ = assessment(alice)
    alice.post(f'/api/plots/{pid}/recommendations', {})
    builtin_pdf = alice.get(f'/api/plots/{pid}/passport.pdf')
    assert b'Recommendations' in builtin_pdf.data and b'Built-in agronomy rules' in builtin_pdf.data
    app.config['GEMINI_API_KEY'] = 'test-key'
    monkeypatch.setattr(spora_llm, 'generate', lambda *args: {'reply': 'AI field guidance', 'provider': 'gemini'})
    alice.post(f'/api/plots/{pid}/recommendations', {'refresh': True})
    ai_pdf = alice.get(f'/api/plots/{pid}/passport.pdf')
    assert b'Recommendations' in ai_pdf.data and b'Gemini' in ai_pdf.data
    assert b'AI-generated guidance can be wrong' in ai_pdf.data


def test_recommendations_require_an_assessment(alice):
    pid = make_plot(alice)
    response = alice.post(f'/api/plots/{pid}/recommendations', {})
    assert response.status_code == 422
