"""SPORA's AI brain (Gemini first, Groq and Mistral fallbacks). Providers are stubbed."""
import io

import pytest

from conftest import GOOD_SOIL, make_plot
from app.services import spora_llm

JPEG = b'\xff\xd8\xff\xe0\x00\x10JFIF' + b'\x00' * 200
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200


@pytest.fixture
def gemini(app, monkeypatch):
    """Gemini 'configured'; records what it was sent and answers with a fixed text."""
    app.config['GEMINI_API_KEY'] = 'test-key'
    seen = {}

    def fake(message, history, context, images):
        seen.update(message=message, history=history, context=context, images=images)
        return 'AI says: plant maize after the first rains.'
    monkeypatch.setattr(spora_llm, '_call_gemini', fake)
    return seen


def ask(client, text, **extra):
    r = client.post('/api/spora', dict({'message': text}, **extra))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def upload(client, data):
    return client.c.post('/api/spora/attachments', data={'file': (io.BytesIO(data), 'f.bin')},
                         headers={'X-CSRFToken': client.token()}, content_type='multipart/form-data').get_json()['attachment']


def test_without_keys_spora_uses_its_built_in_knowledge(alice):
    body = ask(alice, 'What is S1 S2 S3?')
    assert body['source'] != 'Spora AI · Gemini' and 'AI says' not in body['reply']
    assert alice.get('/api/spora/status').get_json()['ai'] == {'enabled': False, 'vision': False, 'note': ''}


def test_ai_answers_when_gemini_is_configured(alice, gemini):
    body = ask(alice, 'When should I plant maize?')
    assert body['reply'].startswith('AI says') and body['source'] == 'Spora AI · Gemini'
    assert gemini['message'] == 'When should I plant maize?'
    chats = alice.get(f'/api/spora/chats/{body["chat_id"]}').get_json()['chat']
    assert chats['messages'][-1]['content'].startswith('AI says')


def test_status_tells_the_farmer_what_is_sent(alice, gemini):
    ai = alice.get('/api/spora/status').get_json()['ai']
    assert ai['enabled'] and ai['vision'] and 'Google Gemini' in ai['note'] and 'without your name' in ai['note']


def test_the_ai_gets_the_farm_data_but_not_the_identity(alice, gemini):
    pid = make_plot(alice, 'Alice Secret Farm')
    alice.post(f'/api/plots/{pid}/soil', GOOD_SOIL)
    alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize', 'currency': 'UGX'})
    ask(alice, 'Is my land good?', plot_id=pid)
    block = spora_llm.build_farm_block(gemini['context'])
    assert 'pH' in block and 'Maize' in block and 'NOT VERIFIED' in block and 'ROI' in block
    assert 'Alice Secret Farm' not in block and 'alice' not in block.lower() and 'coordinates' not in block.lower()
    assert 'Alice Secret Farm' not in spora_llm.system_text(gemini['context'])


def test_earlier_turns_are_sent_as_history(alice, gemini):
    first = ask(alice, 'Tell me about beans')
    ask(alice, 'And how deep do I plant them?', chat_id=first['chat_id'])
    roles = [h['role'] for h in gemini['history']]
    assert roles == ['user', 'assistant'] and 'beans' in gemini['history'][0]['content']


def test_photos_are_shown_to_gemini(alice, gemini):
    att = upload(alice, JPEG)
    body = ask(alice, 'What is wrong with this leaf?', attachment_ids=[att['id']])
    assert len(gemini['images']) == 1 and gemini['images'][0] == (JPEG, 'image/jpeg')
    assert 'cannot look' not in body['reply'] and 'could not look' not in body['reply']


def test_a_photo_alone_gets_the_default_question(alice, gemini):
    att = upload(alice, JPEG)
    ask(alice, '', attachment_ids=[att['id']])
    assert gemini['message'] == spora_llm.DEFAULT_PHOTO_PROMPT


def test_videos_are_not_watched_and_it_says_so(alice, gemini):
    att = upload(alice, MP4)
    body = ask(alice, 'What is this?', attachment_ids=[att['id']])
    assert gemini['images'] == [] and 'cannot watch videos' in body['reply']


def test_groq_answers_text_when_gemini_fails_and_never_sees_photos(alice, app, monkeypatch):
    app.config.update(GEMINI_API_KEY='k', GROQ_API_KEY='g', GROQ_MODEL='some-model')
    monkeypatch.setattr(spora_llm, '_call_gemini', lambda *a: (_ for _ in ()).throw(RuntimeError('quota')))
    monkeypatch.setattr(spora_llm, '_call_groq', lambda m, h, c: 'Groq says: weed early.')
    att = upload(alice, JPEG)
    body = ask(alice, 'Weeding advice?', attachment_ids=[att['id']])
    assert body['reply'].startswith('Groq says') and body['source'] == 'Spora AI · Groq'
    assert 'could not look at your photo' in body['reply']


def test_mistral_is_the_final_text_fallback(alice, app, monkeypatch):
    app.config.update(GEMINI_API_KEY='k', GROQ_API_KEY='g', GROQ_MODEL='some-model',
                      MISTRAL_API_KEY='m', MISTRAL_MODEL='mistral-test')
    monkeypatch.setattr(spora_llm, '_call_gemini', lambda *a: (_ for _ in ()).throw(RuntimeError('gemini down')))
    monkeypatch.setattr(spora_llm, '_call_groq', lambda *a: (_ for _ in ()).throw(RuntimeError('groq down')))
    monkeypatch.setattr(spora_llm, '_call_mistral', lambda *a: 'Mistral says: weed early.')
    body = ask(alice, 'Weeding advice?')
    assert body['reply'].startswith('Mistral says') and body['source'] == 'Spora AI · Mistral AI'


def test_mistral_request_uses_the_configured_model_and_server_key(app, monkeypatch):
    import requests

    seen = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {'choices': [{'message': {'content': 'Hello'}}]}

    def post(url, **kwargs):
        seen.update(url=url, kwargs=kwargs)
        return Response()

    monkeypatch.setattr(requests, 'post', post)
    with app.app_context():
        app.config.update(MISTRAL_API_KEY='test-mistral-key', MISTRAL_MODEL='mistral-test')
        assert spora_llm._call_mistral('Hello', [], {}) == 'Hello'
    assert seen['url'] == 'https://api.mistral.ai/v1/chat/completions'
    assert seen['kwargs']['json']['model'] == 'mistral-test'
    assert seen['kwargs']['headers']['Authorization'] == 'Bearer test-mistral-key'


def test_when_every_provider_fails_the_built_in_answer_is_used(alice, app, monkeypatch):
    app.config['GEMINI_API_KEY'] = 'k'
    monkeypatch.setattr(spora_llm, '_call_gemini', lambda *a: (_ for _ in ()).throw(RuntimeError('boom secret detail')))
    body = ask(alice, 'What is S1 S2 S3?')
    assert body['reply'] and 'secret detail' not in str(body)                # never leak provider errors
    assert 'AI service is not available' in body['source']


def test_ai_can_be_switched_off(alice, app, gemini):
    app.config['SPORA_AI_ENABLED'] = False
    body = ask(alice, 'What is S1 S2 S3?')
    assert 'AI says' not in body['reply']


def test_daily_limit_falls_back_to_built_in_answers(alice, app, gemini):
    app.config['SPORA_AI_DAILY_LIMIT'] = 2
    first = ask(alice, 'q1')
    ask(alice, 'q2', chat_id=first['chat_id'])
    third = ask(alice, 'What is S1 S2 S3?', chat_id=first['chat_id'])
    assert 'AI says' not in third['reply'] and 'daily AI limit' in third['source']


def test_the_daily_limit_is_per_farmer(alice, bob, app, gemini):
    app.config['SPORA_AI_DAILY_LIMIT'] = 1
    ask(alice, 'q1')
    assert ask(bob, 'q1')['reply'].startswith('AI says')


def test_action_buttons_still_come_with_ai_answers(alice, gemini):
    make_plot(alice)
    body = ask(alice, 'What should I do?')
    assert body['reply'].startswith('AI says') and body['actions']          # next-step button from the journey


def test_gemini_request_is_valid_for_the_real_sdk(app):
    """Build the real google-genai objects (no network) to catch API-shape mistakes."""
    pytest.importorskip('google.genai')
    with app.app_context():
        app.config['GEMINI_MODEL'] = 'gemini-test'
        model, contents, config = spora_llm.build_gemini_request(
            'hello', [{'role': 'user', 'content': 'hi'}, {'role': 'assistant', 'content': 'hello'}],
            {'plot': {'area_ha': 2}}, [(JPEG, 'image/jpeg')])
    assert model == 'gemini-test'
    assert [c.role for c in contents] == ['user', 'model', 'user']
    assert len(contents[-1].parts) == 2 and 'Spora AI' in config.system_instruction


def test_groq_messages_are_valid(app):
    with app.app_context():
        msgs = spora_llm.build_groq_messages('hello', [{'role': 'assistant', 'content': 'x'}], {})
    assert [m['role'] for m in msgs] == ['system', 'assistant', 'user'] and 'Spora AI' in msgs[0]['content']


def test_markdown_marks_are_removed_for_the_plain_text_chat():
    raw = '## Advice\n**Plant early.**\n* Weed twice\n- Mulch'
    assert spora_llm.plain_text(raw) == 'Advice\nPlant early.\n• Weed twice\n• Mulch'
