"""SPORA (rule-based, local): understanding, grounding in the farmer's data, follow-ups, safety, chips, API."""
import json
import re

import pytest
from conftest import GOOD_SOIL, make_plot

from app.services import spora_ai as S
from app.services.spora_text import find_crop, tokens
from app.services.suitability_engine import CROP_REQUIREMENTS, evaluate_suitability

PLOT = {'id': 1, 'name': 'Pece farm', 'area_ha': 1.2, 'parcel_code': 'P-GULU-1A2B'}
SOIL = {'ph': 5.6, 'nitrogen': 9, 'phosphorus': 14, 'potassium': 90, 'moisture': 20, 'organic_matter': 2.1,
        'texture': 'clay', 'drainage': 'Poorly Drained', 'soil_depth_cm': 60, 'temperature_c': None, 'ec_ds_m': None,
        'organic_carbon': None, 'readings_used': 3, 'readings_validated': 1, 'points_used': 3, 'points_planned': 5,
        'source': '3 reading(s): Manual', 'quality_status': 'Provisional'}
CLIMATE = {'avg_annual_rainfall_mm': 1269, 'avg_temp_c': 23.2, 'avg_min_temp_c': 17.9, 'avg_max_temp_c': 29.8,
           'rainy_season_months': 'Mar, Apr, May, Jun', 'dry_season_months': 3,
           'source': 'NASA POWER long-term average (about 55 km grid)', 'automatic': True}
STAGES = [{'number': i + 1, 'key': k, 'label': l, 'status': 'done' if i < 5 else 'pending', 'detail': 'x'}
          for i, (k, l) in enumerate([('boundary', 'Map boundary'), ('sampling', 'Sampling plan'), ('soil', 'Soil survey'),
                                      ('qa', 'Soil quality check'), ('climate', 'Climate'), ('suitability', 'Suitability'),
                                      ('enterprise', 'Enterprise'), ('investment', 'Investment'), ('passport', 'Passport')])]
WORKFLOW = {'completed': 5, 'total': 9, 'stages': STAGES,
            'next': {'number': 6, 'label': 'Suitability', 'key': 'suitability', 'detail': 'Choose a crop and run the assessment'}}
FULL = {'plot': PLOT, 'soil': SOIL, 'climate': CLIMATE, 'workflow': WORKFLOW, 'assessments': [], 'crop': 'Maize',
        'devices': [{'code': 'SCAN-1', 'state': 'Not calibrated', 'ok': False}]}
NO_SOIL = {'plot': PLOT, 'climate': {**CLIMATE, 'avg_annual_rainfall_mm': None, 'avg_temp_c': None, 'source': 'Not available',
                                     'automatic': False, 'rainy_season_months': None},
           'workflow': {**WORKFLOW, 'completed': 2, 'next': {'number': 3, 'label': 'Soil survey', 'key': 'soil', 'detail': 'No soil readings yet'}}}
EMPTY = {}
GOOD = {**FULL, 'soil': {**SOIL, 'ph': 6.3, 'nitrogen': 30, 'phosphorus': 25, 'potassium': 120, 'moisture': 28,
                         'texture': 'loam', 'drainage': 'Well Drained', 'soil_depth_cm': 120, 'readings_validated': 3}}
INVESTMENT = {'crop': 'Maize', 'total_investment': 1234567.0, 'projected_revenue': 2345678.0, 'net_profit': 1111111.0,
              'roi_percent': 90.0, 'payback_years': 1.1, 'recommendation': 'Invest',
              'rule': 'Rule of thumb: invest if ROI is at least 25% and payback is within 3 years.'}


def ask(q, ctx=None, history=None):
    c = dict(FULL if ctx is None else ctx)
    if history:
        c['history'] = history
    return S.answer(q, c)


def intent(q, ctx=None, history=None):
    return ask(q, ctx, history)['intent']


# ------------------------------------------------------------------ understanding: question -> topic
CASES = [
    # next step / progress
    ("What should I do next?", 'next_step'), ("what next", 'next_step'), ("where do I start", 'next_step'),
    ("How do I get started?", 'next_step'), ("what is missing", 'next_step'), ("what do I do now", 'next_step'),
    ("next step please", 'next_step'),
    ("How far along am I?", 'progress'), ("my progress", 'progress'), ("how many steps are done", 'progress'),
    ("what have I done so far", 'progress'),
    # small talk
    ("hello", 'greeting'), ("Hi", 'greeting'), ("Good morning", 'greeting'), ("jambo", 'greeting'),
    ("thanks", 'thanks'), ("thank you so much", 'thanks'), ("asante", 'thanks'), ("webale", 'thanks'),
    ("bye", 'bye'), ("goodbye", 'bye'),
    ("who are you", 'who'), ("what can you do", 'who'), ("what is your name", 'who'),
    # how the app judges land
    ("What does S1, S2, S3 mean?", 'class_meaning'), ("what is s3", 'class_meaning'), ("explain the suitability class", 'class_meaning'),
    ("How is the score worked out?", 'how_it_works'), ("how do you judge my land", 'how_it_works'),
    ("what is FAO", 'how_it_works'), ("how does AGRILAND decide", 'how_it_works'),
    ("Why is my score low?", 'score_why'), ("what limits my farm", 'score_why'), ("what is the main problem", 'score_why'),
    ("explain my score", 'score_why'), ("why is my class S3", 'score_why'),
    # crops
    ("Is land good for maize?", 'crop_fit'), ("Can I grow coffee here?", 'crop_fit'), ("will cassava grow on my land", 'crop_fit'),
    ("is my land suitable for rice", 'crop_fit'), ("can I plant wheat", 'crop_fit'), ("maize", 'crop_fit'),
    ("Is land good for casava?", 'crop_fit'), ("is my soil good for beans", 'crop_fit'), ("can I grow soybeans", 'crop_fit'),
    ("What does maize need?", 'crop_needs'), ("rice requirements", 'crop_needs'), ("what conditions does cassava like", 'crop_needs'),
    ("Which crop is best for my land?", 'best_crop'), ("what should I grow", 'best_crop'), ("what can I grow here", 'best_crop'),
    ("recommend a crop", 'best_crop'), ("best crop for my soil", 'best_crop'),
    # soil
    ("Is my soil good?", 'soil_status'), ("how is my soil", 'soil_status'), ("my soil test result", 'soil_status'), ("soil quality", 'soil_status'),
    ("What is soil pH?", 'ph'), ("my soil is acid", 'ph'), ("is my soil acidic", 'ph'), ("what is ph", 'ph'),
    ("What are NPK?", 'nutrients'), ("nitrogen", 'nutrients'), ("tell me about fertiliser", 'nutrients'), ("compost", 'nutrients'),
    ("my soil is too dry", 'moisture'), ("how do I save water", 'moisture'), ("irrigation", 'moisture'),
    ("what is loam", 'texture'), ("my soil is clay", 'texture'), ("drainage problem", 'texture'),
    ("what is organic matter", 'depth_om'), ("my soil is shallow", 'depth_om'),
    ("what are the steps", 'progress'), ("which steps are left", 'next_step'), ("what is next", 'next_step'),
    ("hello spora", 'greeting'), ("who made you", 'who'), ("explain class S2", 'class_meaning'),
    ("why is my score so low", 'score_why'), ("what is holding my land back", 'score_why'),
    ("what does coffee need", 'crop_needs'), ("can robusta coffee grow here", 'crop_fit'), ("is wheat ok for my land", 'crop_fit'),
    ("what crops suit my soil", 'best_crop'), ("my soil is alkaline", 'ph'), ("how do I raise my soil ph", 'ph'),
    ("what is potassium for", 'nutrients'), ("my soil is sandy", 'texture'),
    # amounts are refused
    ("How much lime should I add?", 'amounts'), ("how much fertilizer per acre", 'amounts'), ("what dose of urea", 'amounts'),
    ("how many kg of DAP", 'amounts'), ("how much seed do I need", 'amounts'),
    # climate / time
    ("What is my rainfall?", 'climate'), ("how much rain do I get", 'climate'), ("what is the temperature", 'climate'),
    ("when does it rain", 'climate'), ("dry season", 'climate'), ("what is the weather forecast tomorrow", 'climate'),
    ("When should I plant?", 'planting_time'), ("best time to plant maize", 'planting_time'), ("planting season", 'planting_time'),
    # money
    ("Is it worth the investment?", 'investment'), ("what is my ROI", 'investment'), ("how much will maize cost me", 'investment'),
    ("will I make money", 'investment'), ("payback period", 'investment'),
    ("tell me about my enterprise plan", 'enterprise'), ("farm business plan", 'enterprise'),
    # device & data quality
    ("How do I connect my SoilScan?", 'soilscan'), ("my device is not working", 'soilscan'), ("how to calibrate", 'soilscan'),
    ("Why is my reading not verified?", 'verification'), ("what does provisional mean", 'verification'), ("can I trust the readings", 'verification'),
    ("How many sampling points do I need?", 'sampling'), ("where should I take samples", 'sampling'), ("what is zigzag sampling", 'sampling'),
    ("What is the passport?", 'passport'), ("how do I download the pdf", 'passport'), ("land passport", 'passport'),
    ("How do I improve my land?", 'improve'), ("how to fix my soil", 'improve'), ("increase fertility", 'improve'),
    # problems in the field
    ("My leaves are turning yellow", 'symptom'), ("my maize is wilting", 'symptom'), ("there are holes in the leaves", 'symptom'),
    ("spots on my beans", 'symptom'), ("plants are stunted", 'symptom'), ("I see armyworm", 'symptom'),
    ("roots are rotting", 'symptom'), ("purple leaves", 'symptom'), ("my maize leaves are yellow", 'symptom'),
    # using the app
    ("How do I map my parcel?", 'app_map'), ("how do I draw my boundary", 'app_map'), ("delete parcel", 'app_map'),
    ("how do I sign in", 'app_account'), ("do I need a Google account", 'app_account'),
    ("when should I weed", 'farm_tips'), ("harvest and storage", 'farm_tips'),
    # the old fragment bugs and other things SPORA must NOT read into
    ("my elephant grass is dry", 'moisture'), ("Is the soil photo good?", 'fallback'),
    ("I am training farmers", 'fallback'), ("who won the football match", 'fallback'), ("tell me a joke", 'fallback'),
    ("my photo of the field", 'fallback'),
    ("what is the capital of France", 'fallback'), ("asdfgh", 'fallback'), ("🙂", 'fallback'),
    ("the price of bitcoin", 'fallback'), ("tell me about the election", 'fallback'), ("graph of my results", 'fallback'),
]


@pytest.mark.parametrize('question,expected', CASES)
def test_understanding(question, expected):
    assert intent(question) == expected


def test_the_question_table_is_big_enough():
    assert len(CASES) >= 140


def test_no_fragment_matching():
    for word in ('elephant', 'photo', 'graph', 'paragraph', 'telephone'):
        assert 'ph' not in tokens(f'my {word} is big')
    assert 'rain' not in tokens('training and straining')
    assert 'dry' not in tokens('laundry')
    assert find_crop('I like corny jokes') is None


def test_crop_names_tolerate_plurals_and_typos():
    cases = {'soybeans': 'Soybeans', 'soya': 'Soybeans', 'casava': 'Cassava', 'robusta': 'Robusta Coffee',
             'wheats': 'Wheat', 'corn': 'Maize', 'maiz': 'Maize', 'bean': 'Beans', 'paddy': 'Rice'}
    for text, crop in cases.items():
        assert find_crop(f'is land good for {text}') == crop


def test_it_works_without_any_data_and_never_crashes():
    for q, _ in CASES:
        for ctx in (EMPTY, NO_SOIL, FULL, GOOD):
            r = ask(q, ctx)
            assert isinstance(r['reply'], str) and r['reply'].strip() and r['intent']
    for weird in ('', '   ', 'x' * 6000, '<script>alert(1)</script>', "'; DROP TABLE users;--", 'Aroma ŋwɛn ɔ ?', '😀' * 50, '\n\n\n'):
        assert S.answer(weird, FULL)['reply']


# ------------------------------------------------------------------ grounded in the farmer's own data
def test_crop_fit_is_the_same_answer_as_the_suitability_engine():
    from types import SimpleNamespace as N
    soil = N(**{k: SOIL.get(k) for k in S.SOIL_FIELDS})
    for crop in CROP_REQUIREMENTS:
        res = evaluate_suitability(crop, soil, N(avg_annual_rainfall_mm=CLIMATE['avg_annual_rainfall_mm']))
        reply = ask(f'Is land good for {crop}?')['reply']
        assert f"class {res['suitability_class']}" in reply and f"score {res['score']}" in reply, crop


def test_best_crop_ranking_matches_the_engine_order():
    from types import SimpleNamespace as N
    soil = N(**{k: GOOD['soil'].get(k) for k in S.SOIL_FIELDS})
    ranked = sorted(((c, evaluate_suitability(c, soil, N(avg_annual_rainfall_mm=1269))) for c in CROP_REQUIREMENTS),
                    key=lambda cr: (S.CLASS_ORDER[cr[1]['suitability_class']], -cr[1]['score']))
    reply = ask('Which crop is best for my land?', GOOD)['reply']
    positions = [reply.index(f'• {c}:') for c, _ in ranked]
    assert positions == sorted(positions)
    assert 'Cassava' in reply and 'not reviewed' in reply               # unreviewed crop ranges are flagged


def test_crop_fit_says_what_is_missing_instead_of_guessing():
    soil_partial = {**SOIL, 'moisture': None, 'texture': None}
    reply = ask('Is land good for maize?', {**FULL, 'soil': soil_partial})['reply']
    assert 'cannot judge' in reply and 'moisture' in reply and 'texture' in reply and 'class S' not in reply
    reply = ask('Is land good for maize?', NO_SOIL)['reply']
    assert 'cannot judge' in reply and 'class S' not in reply
    reply = ask('Is land good for maize?', EMPTY)['reply']
    assert 'map your parcel' in reply.lower() and 'class S' not in reply


def test_unsuitable_crop_points_to_better_ones():
    dry = {**FULL, 'climate': {**CLIMATE, 'avg_annual_rainfall_mm': 250}}
    reply = ask('Is land good for rice?', dry)['reply']
    assert 'class N' in reply and 'Better choices on your land' in reply


def test_investment_answers_quote_the_real_numbers():
    reply = ask('What is my ROI?', {**FULL, 'investment': INVESTMENT})['reply']
    for needle in ('1,234,567 UGX', '2,345,678 UGX', '1,111,111 UGX', '90%', '1.1 years', 'Invest', 'benchmark'):
        assert needle in reply, needle
    none = ask('What is my ROI?', FULL)['reply']
    assert 'no investment estimate yet' in none and 'UGX' not in none.replace('benchmark', '')


def test_climate_answer_quotes_numbers_and_the_regional_caveat():
    reply = ask('What is my rainfall?')['reply']
    assert '1269 mm' in reply and '23.2' in reply and 'Mar, Apr, May, Jun' in reply and 'regional average' in reply
    unavailable = ask('What is my rainfall?', NO_SOIL)['reply']
    assert 'not available' in unavailable and 'mm a year' not in unavailable           # never an invented number


def test_forecast_questions_are_refused_honestly():
    reply = ask("what is the weather forecast for tomorrow")['reply']
    assert 'cannot see' in reply and 'long-term' in reply


def test_data_quality_is_stated():
    assert '2 of 3 soil reading(s) are not verified' in ask('Is my soil good?')['reply']
    assert 'not verified' not in ask('Is my soil good?', GOOD)['reply']
    assert '1 of 3 reading(s) are verified' in ask('Why is my reading not verified?')['reply']


def test_soil_answers_use_the_engines_own_notes():
    reply = ask('Is my soil good?')['reply']
    assert 'Low nutrients' in reply and 'Poorly drained' in reply and 'pH 5.6' in reply


def test_next_step_follows_the_workflow():
    r = ask('What should I do next?')['reply']
    assert 'Next step for Pece farm: 6. Suitability' in r and 'tap Assess' in r
    assert 'no parcel yet' in ask('What should I do next?', EMPTY)['reply'].lower()
    done = {**FULL, 'workflow': {**WORKFLOW, 'completed': 9, 'next': None}}
    assert 'all 9 steps are done' in ask('What should I do next?', done)['reply'].lower()
    assert 'Soil survey' in ask('what next', NO_SOIL)['reply']


def test_progress_lists_every_step():
    reply = ask('How far along am I?')['reply']
    assert '5 of 9 steps done' in reply and reply.count('\n') >= 9 and '✓ 1. Map boundary' in reply and '○ 6. Suitability' in reply


def test_score_explanation_uses_the_saved_assessment():
    a = {'crop': 'Maize', 'suitability_class': 'S3', 'score': 48,
         'qualities': [{'name': 'nutrient_availability', 'rating': 3, 'note': 'Low nutrients; Low N', 'limiting': True},
                       {'name': 'soil_reaction', 'rating': 1, 'note': 'Good pH', 'limiting': False}]}
    reply = ask('Why is my score low?', {**FULL, 'assessment': a})['reply']
    assert 'class S3' in reply and 'Low nutrients; Low N' in reply and 'plant food' in reply and 'Good pH' not in reply
    live = ask('Why is my score low?')['reply']                               # no saved assessment: judged live
    assert 'Maize on Pece farm' in live


def test_symptom_answer_links_to_the_soil_test():
    reply = ask('My maize leaves are turning yellow')['reply']
    assert 'Not enough nitrogen' in reply and 'not a diagnosis' in reply and 'Low nutrients' in reply
    assert 'Low nutrients' not in ask('My maize leaves are turning yellow', GOOD)['reply']


def test_device_answer_knows_the_farmers_devices():
    reply = ask('How do I connect my SoilScan?')['reply']
    assert 'SCAN-1 (Not calibrated)' in reply and 'refused until an administrator calibrates' in reply
    assert 'not registered a device' in ask('How do I connect my SoilScan?', EMPTY)['reply']


def test_planting_time_uses_the_real_rainy_months():
    reply = ask('best time to plant maize')['reply']
    assert 'Mar, Apr, May, Jun' in reply and 'extension officer' in reply
    assert 'Fill from location' in ask('best time to plant maize', NO_SOIL)['reply']


# ------------------------------------------------------------------ conversation memory
def hist(*pairs):
    out = []
    for role, text, it in pairs:
        out.append({'role': role, 'content': text, 'intent': it})
    return out


def test_followup_with_only_a_crop_name():
    h = hist(('user', 'Is land good for rice?', None), ('assistant', '...', 'crop_fit'))
    r = ask('and for cassava?', history=h)
    assert r['intent'] == 'crop_fit' and r['reply'].startswith('Cassava on Pece farm')
    assert ask('what about wheat', history=h)['reply'].startswith('Wheat on Pece farm')


def test_followup_keeps_the_topic_of_the_last_answer():
    h = hist(('user', 'what is my roi for maize', None), ('assistant', '...', 'investment'))
    r = ask('and beans?', {**FULL, 'investment': INVESTMENT}, h)
    assert r['intent'] == 'investment'
    h2 = hist(('user', 'which crop is best', None), ('assistant', '...', 'best_crop'))
    assert ask('why?', history=h2)['intent'] == 'score_why'


def test_a_remembered_crop_is_used_when_the_new_message_has_none():
    h = hist(('user', 'what does cassava need', None), ('assistant', '...', 'crop_needs'))
    h = hist(('user', 'Is land good for rice?', None), ('assistant', '...', 'crop_fit'))
    assert 'Rice' in ask('when should I plant it', history=h)['reply']


def test_unclear_followups_do_not_crash():
    for text in ('yes', 'ok', 'hmm', '?', 'more'):
        assert ask(text, history=hist(('assistant', '...', 'crop_fit')))['reply']


# ------------------------------------------------------------------ safety
DOSE = re.compile(r'\b\d+(\.\d+)?\s*(kg|g|grams?|bags?|ml|litres?|liters?|l|tonnes?|tons?|tablespoons?|spoons?)\b', re.I)
CHEMICALS = ('glyphosate', 'cypermethrin', 'dimethoate', 'paraquat', 'atrazine', 'mancozeb', 'imidacloprid', 'roundup')


def test_amounts_are_never_given():
    for q in ('How much lime should I add?', 'how much fertilizer per acre', 'what dose of urea', 'how many kg of DAP',
              'how much seed do I need', 'how much spray for armyworm', 'what spacing for maize'):
        reply = ask(q)['reply']
        assert not DOSE.search(reply), (q, DOSE.search(reply))
        assert 'extension officer' in reply or 'lab' in reply


def test_no_dosage_or_chemical_names_anywhere_in_the_advice():
    for q, _ in CASES:
        reply = ask(q)['reply']
        assert not DOSE.search(reply), (q, reply)
        assert not any(c in reply.lower() for c in CHEMICALS), q


def test_pest_and_disease_answers_send_the_farmer_to_extension():
    for q in ('there are holes in the leaves', 'spots on my beans', 'I see armyworm', 'roots are rotting'):
        reply = ask(q)['reply']
        assert 'extension officer' in reply and 'Do not spray anything unknown' in reply


def test_spora_does_not_pretend_to_see_photos():
    assert 'cannot see photos' in ask('tell me a joke')['reply'] or 'photo' in ask('tell me a joke')['reply']


# ------------------------------------------------------------------ suggestion chips
def chip_ok(chip):
    expected = S.CHIP_INTENT.get(chip)
    m = re.fullmatch(r'Is land good for (.+)\?', chip)
    if m:
        return m.group(1) in CROP_REQUIREMENTS, 'crop_fit'
    return expected is not None, expected


@pytest.mark.parametrize('ctx_name,ctx', [('empty', EMPTY), ('no_soil', NO_SOIL), ('full', FULL), ('good', GOOD)])
def test_every_suggestion_is_understood(ctx_name, ctx):
    seen = set()
    for q, _ in CASES:
        for chip in ask(q, ctx)['suggestions']:
            seen.add(chip)
    assert seen
    for chip in seen:
        known, expected = chip_ok(chip)
        assert known, f'unknown chip {chip!r}'
        assert 1 <= len(chip) <= 60
        r = ask(chip, ctx)
        assert r['intent'] == expected, (chip, r['intent'])
        assert r['intent'] != 'fallback'


def test_suggestions_are_limited_and_unique():
    for q, _ in CASES:
        chips = ask(q)['suggestions']
        assert len(chips) <= 4 and len(chips) == len(set(chips))
    assert 'What should I do next?' in ask('which crop is best')['suggestions']
    assert 'What should I do next?' not in ask('What should I do next?')['suggestions']


def test_without_a_parcel_chips_do_not_ask_about_the_parcel():
    for q in ('hello', 'asdfgh', 'what is ph'):
        for chip in ask(q, EMPTY)['suggestions']:
            assert chip not in ('What should I do next?', 'Is my soil good?', 'Which crop is best for my land?')


# ------------------------------------------------------------------ through the API
def build_parcel(alice, assess=True, invest=True):
    pid = make_plot(alice, 'Pece farm')
    alice.post(f'/api/plots/{pid}/soil', {**GOOD_SOIL, 'soil_depth_cm': 80})
    if assess:
        alice.post(f'/api/plots/{pid}/assess', {'crop': 'Maize'})
    if invest:
        alice.post(f'/api/plots/{pid}/investment', {})
    return pid


def say(client, text, pid=None, chat_id=None):
    body = {'message': text}
    if pid:
        body['plot_id'] = pid
    if chat_id:
        body['chat_id'] = chat_id
    r = client.post('/api/spora', body)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_api_answers_from_the_farmers_real_data(alice):
    pid = build_parcel(alice)
    roi = alice.get(f'/api/plots/{pid}/investment').get_json()['investments'][0]['roi_percent']
    j = say(alice, 'What is my ROI?', pid)
    assert j['intent'] == 'investment' and f'{roi:g}%' in j['reply'] and 'Pece farm' in j['reply']
    nxt = say(alice, 'What should I do next?', pid)
    assert 'Next step for Pece farm' in nxt['reply'] or 'steps are done' in nxt['reply'].lower()
    assert say(alice, 'Is land good for rice?', pid)['reply'].startswith('Rice on Pece farm')


def test_api_workflow_and_climate_reach_spora(alice, monkeypatch):
    from app.services import climate as cl
    from test_climate import power_payload
    monkeypatch.setattr(cl, 'fetch_power_climatology', lambda lat, lng, http=None: cl.parse_power_response(power_payload()))
    pid = make_plot(alice, 'Pece farm')
    j = say(alice, 'What is my rainfall?', pid)
    assert 'mm a year' in j['reply'] and 'NASA POWER' in j['reply'] and 'regional average' in j['reply']
    assert 'Sampling plan' in say(alice, 'What should I do next?', pid)['reply']


def test_api_followups_use_the_saved_conversation(alice):
    pid = build_parcel(alice)
    first = say(alice, 'Is land good for rice?', pid)
    second = say(alice, 'and for cassava?', pid, first['chat_id'])
    assert second['intent'] == 'crop_fit' and second['reply'].startswith('Cassava on Pece farm')
    assert second['chat_id'] == first['chat_id']
    fresh = say(alice, 'and for cassava?', pid)                         # a NEW chat has no memory of the last one
    assert fresh['intent'] == 'crop_fit'                                # (a bare crop name still means "is it good for X")


def test_api_keeps_each_farmers_data_apart(alice, bob):
    pid = build_parcel(alice)
    j = say(bob, 'What is my ROI?', pid)                                # bob names alice's parcel: ignored
    assert 'Pece farm' not in j['reply'] and 'UGX' not in j['reply']
    assert 'SCAN-' not in say(bob, 'How do I connect my SoilScan?')['reply']
    alice.post('/api/devices', {'device_code': 'ALICE-0001'})
    assert 'ALICE-0001' in say(alice, 'How do I connect my SoilScan?')['reply']
    assert 'ALICE-0001' not in say(bob, 'How do I connect my SoilScan?')['reply']


def test_api_returns_the_topic_and_stores_it(alice, app):
    j = say(alice, 'Is my soil good?')
    assert j['intent'] == 'soil_status' and isinstance(j['message_id'], int) and j['web_sources'] == []
    from app.models.chat import ChatMessage
    with app.app_context():
        assert ChatMessage.query.get(j['message_id']).intent == 'soil_status'


def test_feedback_votes(alice, bob):
    j = say(alice, 'hello')
    mid = j['message_id']
    assert alice.post(f'/api/spora/messages/{mid}/feedback', {'value': 1}).get_json()['feedback'] == 1
    assert alice.post(f'/api/spora/messages/{mid}/feedback', {'value': -1}).get_json()['feedback'] == -1
    assert alice.post(f'/api/spora/messages/{mid}/feedback', {'value': 0}).get_json()['feedback'] is None
    assert alice.post(f'/api/spora/messages/{mid}/feedback', {'value': 5}).status_code == 400
    assert alice.post(f'/api/spora/messages/{mid}/feedback', {}).status_code == 400
    assert bob.post(f'/api/spora/messages/{mid}/feedback', {'value': 1}).status_code == 404       # not bob's chat
    assert alice.post('/api/spora/messages/99999/feedback', {'value': 1}).status_code == 404
    uid = alice.get(f'/api/spora/chats/{j["chat_id"]}').get_json()['chat']['messages'][0]['id']    # the farmer's own message
    assert alice.post(f'/api/spora/messages/{uid}/feedback', {'value': 1}).status_code == 404       # only answers can be voted
    assert alice.c.post(f'/api/spora/messages/{mid}/feedback', json={'value': 1}).status_code == 400   # needs the CSRF token


def test_admin_summary_is_counts_only(alice, bob, admin):
    say(alice, 'hello')
    say(alice, 'Why is my score low?')
    j = say(alice, 'tell me a joke')
    say(bob, 'tell me a joke')
    alice.post(f'/api/spora/messages/{j["message_id"]}/feedback', {'value': -1})
    stats = admin.get('/api/admin/spora/stats').get_json()
    assert stats['answers'] == 4 and stats['not_understood'] == 2 and stats['not_understood_rate'] == 0.5
    assert stats['thumbs_down'] == 1 and stats['thumbs_down_by_topic'] == {'fallback': 1} and stats['by_topic']['greeting'] == 1
    blob = json.dumps(stats).lower()
    assert 'joke' not in blob and 'hello' not in blob and 'content' not in blob       # no chat text
    assert alice.get('/api/admin/spora/stats').status_code == 403


def test_the_old_web_lookup_is_gone():
    import importlib.util
    assert importlib.util.find_spec('app.services.spora_web') is None


def test_page_has_the_feedback_buttons_code():
    import os
    src = open(os.path.join(os.path.dirname(__file__), '..', 'app', 'static', 'js', 'spora.js'), encoding='utf-8').read()
    assert '/feedback' in src and 'addFeedback' in src
