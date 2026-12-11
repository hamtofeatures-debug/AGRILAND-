"""SPORA: AGRILAND's farm assistant. Rule-based and fully local (no external AI service).

How it answers
  1. Understands the question on whole words (spora_text), remembers the last topic and crop so
     follow-ups work ("and for cassava?", "why?").
  2. Reads the farmer's OWN data from the app: workflow step, soil, climate, assessments, investment,
     enterprise, devices. It quotes real numbers and says where they are missing; it never invents any.
  3. Judges any crop on the farmer's parcel LIVE with the same suitability engine as the Suitability
     screen, so SPORA and the app can never disagree.
  4. Is honest about data quality (unverified readings, regional rainfall) and never gives
     amounts for fertiliser, lime, seed or sprays.
"""
from difflib import get_close_matches
from types import SimpleNamespace

from app.services import spora_knowledge as K
from app.services.spora_text import find_crop, score, stem, tokens
from app.services.suitability_engine import (CROP_REQUIREMENTS, PLAIN_LIMITING, evaluate_suitability,
                                             load_crop_climate, rate_all_qualities)

CLASS_ORDER = {'S1': 1, 'S2': 2, 'S3': 3, 'N': 4}
CLASS_WORDS = {'S1': 'very good', 'S2': 'fair', 'S3': 'weak', 'N': 'not suitable'}
SOIL_FIELDS = ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'organic_matter', 'organic_carbon',
               'temperature_c', 'ec_ds_m', 'soil_depth_cm', 'texture', 'drainage')

STAGE_HELP = {
    'boundary': 'Open Map, tap the corners of your land, fill in the names and save.',
    'sampling': 'On the Map screen tap "Plan sampling points". You will visit each point to take a soil reading.',
    'soil': ('Open Soil. Stand on a sampling point, tap "Connect SoilScan" and press the button on the device. '
             'Or type your readings by hand (they are used, but marked not verified).'),
    'qa': 'Readings are checked automatically. Readings sent by a calibrated SoilScan at the right spot become verified.',
    'climate': 'Open Climate and tap "Fill from location", or type your own rainfall.',
    'suitability': 'Open Suitability, choose a crop and tap Assess.',
    'enterprise': 'Open Enterprise and save the plan for the crop you assessed.',
    'investment': 'Open Investment, choose the assessed crop and tap Calculate.',
    'passport': 'Open Passport and download the PDF.',
}

# Each intent: words (1 point each) and phrases (3 points each), matched on whole words.
# `min` = points needed (default 2). `crop` = the intent needs a crop name in the message.
INTENTS = {
    'next_step': {'phrases': ['what next', 'next step', 'what should i do', 'what do i do', 'what now',
                              'where do i start', 'how do i start', 'how to start', 'get started',
                              'what is missing', 'what is left', 'what else', 'where to start', 'what is next',
                              'steps are left', 'steps left', 'what remains', 'what is remaining',
                              'which steps'], 'min': 3},
    'progress': {'words': ['progress'], 'phrases': ['how far', 'steps done', 'how many steps', 'what have i done',
                                                    'my steps', 'where am i', 'steps complete', 'my progress',
                                                    'what are the steps', 'list the steps', 'all the steps'], 'min': 1},
    'greeting': {'words': ['hi', 'hello', 'hey', 'jambo', 'mambo', 'habari', 'morning', 'afternoon', 'evening'],
                 'phrases': ['good morning', 'good afternoon', 'good evening'], 'min': 1, 'short': 6},
    'thanks': {'words': ['thanks', 'thank', 'asante', 'webale', 'apwoyo'], 'min': 1, 'short': 6},
    'bye': {'words': ['bye', 'goodbye', 'farewell'], 'min': 1, 'short': 5},
    'who': {'phrases': ['who are you', 'who made you', 'who created you', 'who built you', 'what are you', 'your name', 'about spora', 'what can you do',
                        'what do you do', 'what can you help'], 'min': 3},
    'class_meaning': {'words': ['s1', 's2', 's3'], 'phrases': ['suitability class', 'what is class', 'class meaning',
                                                               'what does class', 'what is s1', 'what does s1'], 'min': 1},
    'how_it_works': {'words': ['fao'], 'phrases': ['how do you judge', 'how do you decide', 'how does agriland',
                                                   'how is land judged', 'how are you scoring', 'how is the score',
                                                   'how do you rate', 'land quality', 'how does it work',
                                                   'how do you calculate', 'score worked out', 'worked out'], 'min': 1},
    'score_why': {'words': ['why', 'limit', 'limiting', 'weak', 'problem', 'reason', 'explain', 'low'],
                  'phrases': ['my score', 'my class', 'low score', 'what limits', 'main problem', 'weak point',
                              'what is holding', 'holding back', 'held back', 'what is wrong'],
                  'min': 2},
    'crop_fit': {'words': ['grow', 'cultivate', 'suitable', 'suit', 'plant', 'fit', 'good', 'work', 'yield'],
                 'phrases': ['good for', 'can i grow', 'can i plant', 'will it grow', 'is land good',
                             'grow here', 'is my land good'], 'min': 1, 'crop': True},
    'crop_needs': {'words': ['need', 'require', 'requirement', 'like', 'want', 'condition'],
                   'phrases': ['what does', 'best soil for', 'conditions for'], 'min': 1, 'crop': True},
    'best_crop': {'words': ['recommend'], 'phrases': ['recommend a crop', 'recommend crop', 'which crop', 'best crop', 'what crop', 'what can i grow',
                                                      'what should i grow', 'what should i plant', 'crop for my',
                                                      'most suitable', 'what to grow', 'what to plant',
                                                      'crops for my', 'crop is best', 'crop suit']},
    'soil_status': {'words': ['soil'], 'phrases': ['is my soil good', 'soil test', 'soil result', 'soil results',
                                                   'soil reading', 'how is my soil', 'soil status', 'soil quality',
                                                   'my soil results', 'my soil status']},
    'ph': {'words': ['ph', 'acid', 'acidic', 'alkaline', 'lime', 'sour'], 'phrases': ['soil ph', 'what is ph'], 'min': 1},
    'nutrients': {'words': ['nutrient', 'npk', 'nitrogen', 'phosphorus', 'potassium', 'fertiliser', 'fertilizer',
                            'manure', 'compost', 'urea', 'dap'], 'min': 1},
    'amounts': {'words': ['kg', 'dose', 'dosage', 'quantity', 'amount'],
                'phrases': ['how much lime', 'how much fertiliser', 'how much fertilizer', 'how much manure',
                            'how much seed', 'how much spray', 'how many kg', 'how many bags', 'what amount',
                            'what quantity', 'what dose', 'how much should i', 'how much do i', 'amount of',
                            'per acre', 'per hectare', 'how much urea', 'how much dap'], 'min': 3},
    'moisture': {'words': ['moisture', 'water', 'drought', 'irrigation', 'irrigate', 'wet', 'mulch', 'dry'], 'min': 1},
    'texture': {'words': ['texture', 'clay', 'sand', 'sandy', 'loam', 'drainage', 'drain', 'waterlogged'], 'min': 1},
    'depth_om': {'words': ['depth', 'deep', 'shallow', 'organic', 'humus', 'carbon'],
                 'phrases': ['organic matter', 'soil depth'], 'min': 1},
    'climate': {'words': ['rain', 'rainfall', 'rainy', 'temperature', 'climate', 'weather', 'forecast', 'mm', 'season'],
                'phrases': ['dry season', 'wet season', 'rainy season', 'how much rain', 'my rainfall',
                            'when does it rain'], 'min': 1},
    'planting_time': {'phrases': ['when to plant', 'when should i plant', 'planting time', 'best time to plant',
                                  'planting season', 'when to sow', 'when do i plant', 'time to plant',
                                  'when can i plant'], 'min': 3},
    'investment': {'words': ['invest', 'investment', 'roi', 'cost', 'profit', 'payback', 'money', 'income',
                             'revenue', 'expense', 'budget', 'finance', 'worth', 'loan', 'return', 'earn'],
                   'phrases': ['is it worth', 'make money', 'how much will'], 'min': 1},
    'enterprise': {'words': ['enterprise'], 'phrases': ['business plan', 'farm plan', 'farm business'], 'min': 1},
    'soilscan': {'words': ['soilscan', 'device', 'probe', 'sensor', 'calibrate', 'calibration', 'qr', 'bluetooth',
                           'wifi', 'scanner'], 'phrases': ['connect soilscan', 'my device', 'device key',
                                                           'register device', 'register my'], 'min': 1},
    'verification': {'words': ['verified', 'verification', 'provisional', 'unverified', 'validate', 'validated',
                               'reliable', 'accurate', 'warning', 'rejected', 'trust'],
                     'phrases': ['not verified', 'why not verified'], 'min': 1},
    'sampling': {'words': ['sampling', 'sample', 'zigzag', 'grid'], 'phrases': ['sampling point', 'how many points',
                                                                                'where to test', 'where to sample',
                                                                                'plan points', 'soil points'],
                 'min': 1},
    'passport': {'words': ['passport', 'pdf', 'certificate', 'download'], 'phrases': ['land passport', 'my report'],
                 'min': 1},
    'improve': {'words': ['improve', 'fix', 'amend', 'boost', 'increase', 'restore', 'fertile', 'fertility',
                          'recover', 'repair', 'enrich'], 'phrases': ['how do i improve', 'how to improve',
                                                                      'make my soil', 'better yield'], 'min': 1},
    'app_map': {'words': ['boundary', 'polygon'], 'phrases': ['how do i map', 'draw my', 'map my', 'save my parcel',
                                                              'new parcel', 'add a parcel', 'edit parcel',
                                                              'delete parcel'], 'min': 1},
    'app_account': {'words': ['google', 'login'], 'phrases': ['sign in', 'log in', 'my account', 'create account',
                                                              'how do i register'], 'min': 1},
    'farm_tips': {'words': ['weed', 'weeding', 'spacing', 'seed', 'harvest', 'storage', 'mulching'], 'min': 1},
}
# in a tie, the first of these wins
PRIORITY = ['amounts', 'symptom', 'next_step', 'progress', 'class_meaning', 'how_it_works', 'best_crop',
            'planting_time', 'crop_fit', 'crop_needs', 'score_why', 'verification', 'soilscan', 'sampling',
            'investment', 'enterprise', 'passport', 'climate', 'improve', 'ph', 'nutrients', 'texture', 'depth_om',
            'moisture', 'soil_status', 'app_map', 'app_account', 'farm_tips', 'who', 'greeting', 'thanks', 'bye']
CROP_INTENTS = {'crop_fit', 'crop_needs', 'investment', 'planting_time'}
SYMPTOM_WORDS = sorted({w for s in K.SYMPTOMS for w in s['words']} | {'leaf', 'leave', 'dying', 'dead', 'die'})

# every suggestion chip: its text must be understood by SPORA (tests check this)
CHIP_INTENT = {
    'What should I do next?': 'next_step', 'How far along am I?': 'progress',
    'Which crop is best for my land?': 'best_crop', 'Why is my score low?': 'score_why',
    'Is my soil good?': 'soil_status', 'What does S1, S2, S3 mean?': 'class_meaning',
    'How do I improve my land?': 'improve', 'What is my rainfall?': 'climate',
    'Is it worth the investment?': 'investment', 'Why is my reading not verified?': 'verification',
    'How do I connect my SoilScan?': 'soilscan', 'How is the score worked out?': 'how_it_works',
    'When should I plant?': 'planting_time', 'What is soil pH?': 'ph', 'What is the passport?': 'passport',
    'How many sampling points do I need?': 'sampling', 'My leaves are turning yellow': 'symptom',
    'How do I map my parcel?': 'app_map',
}


# ---------------------------------------------------------------- context helpers
def _d(ctx, key):
    v = ctx.get(key)
    return v if isinstance(v, dict) else {}


def _soil_ns(soil):
    return SimpleNamespace(**{f: soil.get(f) for f in SOIL_FIELDS}) if soil else None


def _climate_ns(climate):
    return SimpleNamespace(avg_annual_rainfall_mm=climate.get('avg_annual_rainfall_mm')) if climate else None


def _money(v):
    return f'{v:,.0f} UGX' if isinstance(v, (int, float)) else 'not available'


def _num(v, unit=''):
    return 'not available' if v is None else f'{v:g}{unit}'


def _plot_name(ctx):
    return _d(ctx, 'plot').get('name') or 'your parcel'


def _data_note(ctx, soil=True, climate=False):
    notes = []
    s = _d(ctx, 'soil')
    if soil and s.get('readings_used'):
        unverified = s['readings_used'] - s.get('readings_validated', 0)
        if unverified:
            notes.append(f"{unverified} of {s['readings_used']} soil reading(s) are not verified yet.")
    c = _d(ctx, 'climate')
    if climate and c.get('automatic'):
        notes.append('Rainfall and temperature are a regional average (about 55 km), not measured on your parcel.')
    return ' '.join(notes)


def _missing_soil(soil_ns):
    from app.security import missing_soil_inputs
    return missing_soil_inputs(soil_ns) if soil_ns is not None else ['soil readings']


def _live(crop, ctx):
    """Judge `crop` on this parcel now. Returns (result, None) or (None, reason)."""
    soil = _soil_ns(_d(ctx, 'soil') or None)
    missing = _missing_soil(soil)
    if missing:
        if missing == ['soil readings']:
            return None, 'I do not have any soil readings for this parcel yet.'
        return None, 'I still need: ' + ', '.join(missing) + '.'
    return evaluate_suitability(crop, soil, _climate_ns(_d(ctx, 'climate'))), None


def _quality_line(name, d):
    label = K.QUALITY_LABELS.get(name, name.replace('_', ' '))
    return f"• {label}: {K.RATING_WORDS.get(d['rating'], '?')}. {d['note']}"


def _crop_for(ctx, crop):
    """The crop to talk about: the one named, else the last one discussed, the one chosen in the app,
    or the last assessed."""
    for c in (crop, ctx.get('last_crop'), ctx.get('crop'), _d(ctx, 'assessment').get('crop')):
        if c in CROP_REQUIREMENTS:
            return c
    return None


# ---------------------------------------------------------------- intent detection
def _symptom_hits(toks):
    """Symptom entries whose words appear in the message."""
    return [e for e in K.SYMPTOMS if any(stem(w) in toks for w in e['words'])]


def detect(message, ctx):
    """Returns (intent, crop, followup_note)."""
    toks = tokens(message)
    crop = find_crop(message)
    last_intent = ctx.get('last_intent')
    scores = {}
    for name, spec in INTENTS.items():
        sc = score(toks, spec)
        if spec.get('short') and len(toks) > spec['short']:
            sc = 0
        if spec.get('crop') and not crop:
            sc = 0
        if sc:
            scores[name] = sc
    for name in ('crop_fit', 'crop_needs'):
        # a crop name plus a real crop phrase ("good for", "can i grow"...) is a strong signal; a lone verb like
        # "plant" is not, so "when should I plant maize" stays a planting-time question
        if scores.get(name, 0) >= 2:
            scores[name] += 3
    sym = _symptom_hits(toks)
    if sym:
        scores['symptom'] = 2 + len(sym)

    best, best_score = None, 0
    for name in PRIORITY:
        sc = scores.get(name, 0)
        if sc >= INTENTS.get(name, {}).get('min', 2 if name != 'symptom' else 2) and sc > best_score:
            best, best_score = name, sc
    if best is None:
        if crop:
            return (last_intent if last_intent in CROP_INTENTS else 'crop_fit'), crop, 'followup'
        if last_intent and any(w in toks for w in ('why', 'how', 'explain', 'more', 'detail', 'really')):
            return ('score_why' if last_intent in ('crop_fit', 'best_crop') else last_intent), None, 'followup'
        return 'fallback', crop, None
    return best, crop, None


# ---------------------------------------------------------------- handlers
def h_greeting(ctx, crop):
    nxt = _d(_d(ctx, 'workflow'), 'next')
    msg = "Hello! I am SPORA, your farm helper. I know your parcel data and can explain it in simple words."
    if _d(ctx, 'plot'):
        msg += f"\n\nYou are working on {_plot_name(ctx)}."
        if nxt:
            msg += f" Your next step is {nxt['number']}. {nxt['label']}."
    else:
        msg += "\n\nStart by mapping your parcel on the Map screen."
    return msg


def h_who(ctx, crop):
    return ("I am SPORA, the AGRILAND farm helper. I can:\n• tell you your next step\n• judge any crop on YOUR soil and rainfall\n"
            "• explain your score and what limits your land\n• explain soil, rainfall and your investment numbers\n"
            "• help with SoilScan and your passport\n• give general tips for crop problems\n\n"
            "I use only your own data and never guess numbers. I cannot see photos or give amounts for fertiliser or sprays.")


def h_thanks(ctx, crop):
    return "You are welcome! Ask me anything else about your parcel."


def h_bye(ctx, crop):
    return "Goodbye! Come back any time. Good luck with your farm."


def h_next_step(ctx, crop):
    wf = _d(ctx, 'workflow')
    if not _d(ctx, 'plot'):
        return ("You have no parcel yet. Your first step: open the Map screen, tap the corners of your land, "
                "fill in the names and save. The next steps come after that.")
    nxt = wf.get('next')
    if not nxt:
        return (f"Great work: all {wf.get('total', 9)} steps are done for {_plot_name(ctx)}. "
                "Open Passport to download your PDF. You can also assess another crop.")
    return (f"Next step for {_plot_name(ctx)}: {nxt['number']}. {nxt['label']}.\n{nxt['detail']}.\n\n"
            f"{STAGE_HELP.get(nxt['key'], '')}")


def h_progress(ctx, crop):
    wf = _d(ctx, 'workflow')
    if not wf.get('stages'):
        return "No parcel yet, so no progress. Start on the Map screen."
    lines = []
    for s in wf['stages']:
        mark = '✓' if s['status'] in ('done', 'attention') else ('🔒' if s['status'] == 'locked' else '○')
        lines.append(f"{mark} {s['number']}. {s['label']}: {s['detail']}")
    return f"{_plot_name(ctx)}: {wf.get('completed', 0)} of {wf.get('total', 9)} steps done.\n\n" + '\n'.join(lines)


def h_class_meaning(ctx, crop):
    a = _d(ctx, 'assessment')
    extra = (f"\n\nYour {a['crop']} result is {a['suitability_class']} ({CLASS_WORDS.get(a['suitability_class'], '')})."
             if a.get('suitability_class') else '')
    return K.CLASS_MEANING + extra


def h_how_it_works(ctx, crop):
    return K.HOW_IT_WORKS


def h_crop_needs(ctx, crop):
    crop = _crop_for(ctx, crop)
    if not crop:
        return "Which crop? For example: Maize, Rice, Beans, Soybeans, Cassava, Wheat or Robusta Coffee."
    reqs = CROP_REQUIREMENTS[crop]
    strict = [K.QUALITY_LABELS[q] for q, r in reqs.items() if r <= 1 and q in K.QUALITY_LABELS]
    easy = [K.QUALITY_LABELS[q] for q, r in reqs.items() if r >= 3 and q in K.QUALITY_LABELS]
    cfg = load_crop_climate().get(crop, {})
    lines = [f"What {crop} needs, as used by AGRILAND:"]
    if cfg:
        lines.append(f"• Rain: about {cfg['min_rainfall_mm']} to {cfg['max_rainfall_mm']} mm a year")
        lines.append(f"• Soil depth: at least {cfg['min_depth_cm']} cm")
    lines.append('• Needs very good: ' + (', '.join(strict) if strict else 'nothing special. A fair soil is enough for most things'))
    if easy:
        lines.append('• Copes with weaker: ' + ', '.join(easy))
    if cfg and not cfg.get('reviewed', True):
        lines.append('\nThe rain and depth ranges for this crop are general values that are not reviewed yet. Check with an extension officer.')
    if _d(ctx, 'plot'):
        lines.append(f"\nAsk me \"Is land good for {crop}?\" and I will judge it on {_plot_name(ctx)}.")
    return '\n'.join(lines)


def h_crop_fit(ctx, crop):
    crop = _crop_for(ctx, crop)
    if not crop:
        return "Which crop do you mean? For example: Maize, Rice, Beans, Soybeans, Cassava, Wheat or Robusta Coffee."
    if not _d(ctx, 'plot'):
        return (f"First map your parcel and add soil readings, then I can judge {crop} on your own land.\n\n" +
                h_crop_needs(ctx, crop))
    res, why = _live(crop, ctx)
    if res is None:
        return f"I cannot judge {crop} on {_plot_name(ctx)} yet. {why}\nAdd that on the Soil screen and ask me again."
    klass = res['suitability_class']
    lines = [f"{crop} on {_plot_name(ctx)}: class {klass} ({CLASS_WORDS[klass]}), score {res['score']}."]
    limiting = [(n, d) for n, d in res['qualities'].items() if d['limiting']]
    if limiting:
        limiting.sort(key=lambda x: -x[1]['rating'])
        lines.append('\nWhat holds it back:')
        lines.extend(_quality_line(n, d) for n, d in limiting[:3])
        lines.append('\n' + PLAIN_LIMITING.get(res['most_limiting'], ''))
    else:
        lines.append('\nNo land strength is holding this crop back.')
    lines.append(f"\n({res['coverage']})")
    if res.get('unreviewed_ranges'):
        lines.append('The rain and depth ranges for this crop are general values that are not reviewed yet.')
    note = _data_note(ctx, soil=True, climate=True)
    if note:
        lines.append(note)
    saved = [a for a in ctx.get('assessments', []) if a.get('crop') == crop]
    lines.append('\nThis is a quick check. ' + ('You already saved an assessment for it.' if saved else
                 'Run the Suitability step to save it and unlock Enterprise and Investment.'))
    if klass == 'N':
        others = _rank(ctx, exclude=crop)[:2]
        if others:
            lines.append('Better choices on your land: ' + ', '.join(f'{c} ({r["suitability_class"]})' for c, r in others) + '.')
    return '\n'.join(lines)


def _rank(ctx, exclude=None):
    out = []
    for crop in CROP_REQUIREMENTS:
        if crop == exclude:
            continue
        res, _ = _live(crop, ctx)
        if res is not None:
            out.append((crop, res))
    out.sort(key=lambda cr: (CLASS_ORDER[cr[1]['suitability_class']], -cr[1]['score']))
    return out


def h_best_crop(ctx, crop):
    if not _d(ctx, 'plot'):
        return "Map your parcel and add soil readings first. Then I can compare all the crops on your own land."
    ranked = _rank(ctx)
    if not ranked:
        _res, why = _live('Maize', ctx)
        return f"I cannot compare crops on {_plot_name(ctx)} yet. {why}"
    lines = [f"Crops ranked for {_plot_name(ctx)} (best first):"]
    for crop_name, res in ranked:
        lines.append(f"• {crop_name}: {res['suitability_class']} ({CLASS_WORDS[res['suitability_class']]}), score {res['score']}")
    unrev = [c for c, r in ranked if r.get('unreviewed_ranges')]
    if unrev:
        lines.append('\nRain and depth ranges for ' + ', '.join(unrev) + ' are general values that are not reviewed yet.')
    lines.append('\nNext: run the Suitability step for your favourite crop, then check its Investment numbers. Good land is not the same as good profit.')
    note = _data_note(ctx, soil=True, climate=True)
    return '\n'.join(lines) + ('\n' + note if note else '')


def h_score_why(ctx, crop):
    a = _d(ctx, 'assessment')
    if a.get('qualities'):
        lines = [f"Your {a['crop']} result for {_plot_name(ctx)} is class {a['suitability_class']}, score {a['score']}."]
        limiting = [q for q in a['qualities'] if q.get('limiting')]
        if limiting:
            limiting.sort(key=lambda q: -q['rating'])
            lines.append('\nWhy it is not higher:')
            lines.extend(f"• {K.QUALITY_LABELS.get(q['name'], q['name'])}: {K.RATING_WORDS.get(q['rating'], '?')}. {q['note']}" for q in limiting[:3])
            lines.append('\n' + PLAIN_LIMITING.get(limiting[0]['name'], ''))
        else:
            lines.append('\nNothing is holding it back: every land strength is good enough for this crop.')
        note = _data_note(ctx, soil=True, climate=True)
        return '\n'.join(lines) + ('\n\n' + note if note else '')
    cr = _crop_for(ctx, crop)
    if cr and _d(ctx, 'plot'):
        return h_crop_fit(ctx, cr)
    return "You have no saved assessment yet. Add soil readings, then open the Suitability step and choose a crop. After that I can explain your score."


def _soil_values(ctx):
    s = _d(ctx, 'soil')
    parts = []
    for key, label, unit in (('ph', 'pH', ''), ('nitrogen', 'N', ' ppm'), ('phosphorus', 'P', ' ppm'),
                             ('potassium', 'K', ' ppm'), ('moisture', 'moisture', '%')):
        if s.get(key) is not None:
            parts.append(f'{label} {s[key]:g}{unit}')
    return ', '.join(parts)


def h_soil_status(ctx, crop):
    s = _d(ctx, 'soil')
    if not s:
        return ("I do not see any soil readings for this parcel yet. Open Soil and add a reading from your SoilScan or type one by hand. "
                "Then I can tell you how your soil looks.")
    soil = _soil_ns(s)
    quals = rate_all_qualities(soil)
    head = f"Soil of {_plot_name(ctx)} ({s.get('source', 'readings')}):\n{_soil_values(ctx)}"
    lines = [head, '']
    for name, (rating, note) in quals.items():
        lines.append(_quality_line(name, {'rating': rating, 'note': note}))
    weak = [K.QUALITY_LABELS[n] for n, (r, _x) in quals.items() if r >= 3]
    lines.append('\n' + (('Weak points: ' + ', '.join(weak) + '. Ask me "How do I improve my land?"') if weak else
                         'No weak points in the basic soil checks. Good.'))
    note = _data_note(ctx)
    return '\n'.join(lines) + ('\n' + note if note else '')


def _concept(ctx, key, quality):
    text = K.CONCEPTS[key]
    s = _d(ctx, 'soil')
    if s:
        rating, note = rate_all_qualities(_soil_ns(s))[quality]
        text += f"\n\nYour soil: {note} ({K.RATING_WORDS.get(rating, '?')})."
        if key == 'ph' and s.get('ph') is not None:
            text += f" Measured pH: {s['ph']:g}."
        if key == 'nutrients':
            text += ' ' + _soil_values(ctx).split(', moisture')[0] + '.'
        n = _data_note(ctx)
        if n:
            text += '\n' + n
    return text


def h_ph(ctx, crop):
    return _concept(ctx, 'ph', 'soil_reaction')


def h_nutrients(ctx, crop):
    return _concept(ctx, 'nutrients', 'nutrient_availability')


def h_moisture(ctx, crop):
    return _concept(ctx, 'moisture', 'moisture_availability')


def h_texture(ctx, crop):
    return _concept(ctx, 'texture', 'oxygen_availability')


def h_depth_om(ctx, crop):
    s = _d(ctx, 'soil')
    text = K.CONCEPTS['depth']
    if s.get('soil_depth_cm') is not None:
        text += f"\n\nYour measured soil depth: {s['soil_depth_cm']:g} cm."
    if s.get('organic_matter') is not None:
        text += f" Organic matter: {s['organic_matter']:g}%."
    return text


def h_amounts(ctx, crop):
    text = K.AMOUNTS_REPLY
    if _d(ctx, 'soil'):
        text += f"\n\nYour soil numbers for the lab or extension officer: {_soil_values(ctx)}."
    return text


def h_climate(ctx, crop):
    toks = ctx.get('_tokens', [])
    if any(w in toks for w in ('forecast', 'tomorrow', 'today')):
        return ("I cannot see today's weather or a forecast. I only know the long-term climate of your area. "
                "For a forecast, use your local meteorological service.")
    c = _d(ctx, 'climate')
    if not _d(ctx, 'plot'):
        return "Map your parcel first. Then I can show the rainfall and temperature of your area."
    if c.get('avg_annual_rainfall_mm') is None and c.get('avg_temp_c') is None:
        return ("Climate for this parcel is not available yet. Open the Climate screen and tap \"Fill from location\", "
                "or type the rainfall you know. I do not guess weather numbers.")
    lines = [f"Climate of {_plot_name(ctx)}:",
             f"• Rainfall: {_num(c.get('avg_annual_rainfall_mm'), ' mm a year')}",
             f"• Average temperature: {_num(c.get('avg_temp_c'), ' °C')}"]
    if c.get('avg_min_temp_c') is not None and c.get('avg_max_temp_c') is not None:
        lines.append(f"• Typical range: {c['avg_min_temp_c']:g} to {c['avg_max_temp_c']:g} °C")
    if c.get('rainy_season_months'):
        lines.append(f"• Rainy months (50 mm or more): {c['rainy_season_months']}")
        lines.append(f"• Longest dry spell: {c.get('dry_season_months')} month(s)")
    lines.append(f"Source: {c.get('source')}.")
    if c.get('automatic'):
        lines.append('This is a regional average (about 55 km), not measured on your parcel. If you know your own rainfall, type it in the Climate screen.')
    return '\n'.join(lines)


def h_planting_time(ctx, crop):
    c = _d(ctx, 'climate')
    crop = _crop_for(ctx, crop)
    head = f"Planting {crop}: " if crop else 'Planting time: '
    if c.get('rainy_season_months'):
        return (head + f"plant when the reliable rains start. In your area the rainy months (50 mm or more) are {c['rainy_season_months']}, "
                f"with a dry spell of up to {c.get('dry_season_months')} month(s). "
                "This is a regional average, so ask your extension officer for the exact dates for your crop and variety.")
    return (head + "plant when the reliable rains start, not at the first shower. Open the Climate screen and tap \"Fill from location\" "
            "and I can show your rainy months. Your extension officer can give exact dates.")


def h_investment(ctx, crop):
    inv = _d(ctx, 'investment')
    if not _d(ctx, 'plot'):
        return "Map your parcel and run the Suitability step first. Then the Investment step can estimate cost, revenue and ROI."
    if not inv:
        a = ctx.get('assessments') or []
        if not a:
            return ("There is no investment estimate yet. First add soil readings and run the Suitability step for a crop. "
                    "Then Enterprise, then Investment. Land that is not suitable is never recommended.")
        return f"You have assessed {', '.join(x['crop'] for x in a)}. Open Investment, choose a crop and tap Calculate."
    lines = [f"{inv['crop']} on {_plot_name(ctx)} (benchmark estimate):",
             f"• Total cost: {_money(inv.get('total_investment'))}",
             f"• Expected revenue: {_money(inv.get('projected_revenue'))}",
             f"• Net profit: {_money(inv.get('net_profit'))}",
             f"• ROI: {_num(inv.get('roi_percent'), '%')}",
             f"• Payback: {_num(inv.get('payback_years'), ' years') if inv.get('payback_years') is not None else 'not reached'}",
             f"\nResult: {inv.get('recommendation')}. {inv.get('rule', '')}",
             "These are benchmark costs, yields and prices in UGX, not a loan appraisal. Check local prices before you decide."]
    return '\n'.join(lines)


def h_enterprise(ctx, crop):
    e = _d(ctx, 'enterprise')
    if e:
        return (f"Your enterprise plan: {e.get('enterprise_name')} ({e.get('enterprise_type')}), {e.get('production_system')}. "
                f"Feasibility score {e.get('feasibility_score')}. Open Enterprise to see inputs, labour and infrastructure.")
    if not ctx.get('assessments'):
        return "The Enterprise step comes after Suitability. Add soil readings and assess a crop first."
    return "Open Enterprise, choose the type and save. I will use your assessed crop to suggest inputs, labour and infrastructure."


def h_soilscan(ctx, crop):
    devs = ctx.get('devices') or []
    lines = ["Using the SoilScan:", "1. Scan tab: register the serial and copy the device key (shown once).",
             "2. Put the key and server address in the device. An administrator must calibrate it.",
             "3. Soil tab: choose the sampling point, stand on it, tap \"Connect SoilScan\", press the device button.",
             "The reading arrives by Wi-Fi and is checked automatically."]
    if devs:
        lines.append('\nYour devices: ' + '; '.join(f"{d['code']} ({d['state']})" for d in devs) + '.')
        if any(not d['ok'] for d in devs):
            lines.append('A device that is not calibrated is refused until an administrator calibrates it.')
    else:
        lines.append('\nYou have not registered a device yet.')
    return '\n'.join(lines)


def h_verification(ctx, crop):
    s = _d(ctx, 'soil')
    text = K.CONCEPTS['verified']
    if s.get('readings_used'):
        text += (f"\n\nYour parcel: {s.get('readings_validated', 0)} of {s['readings_used']} reading(s) are verified. "
                 "Verified readings come from a calibrated SoilScan, sent over Wi-Fi, from the sampling point.")
    return text


def h_sampling(ctx, crop):
    wf = _d(ctx, 'workflow')
    st = next((x for x in wf.get('stages', []) if x['key'] == 'sampling'), None)
    text = ("Sampling points tell you where to test. AGRILAND spreads points across the parcel in a zigzag so the "
            "result represents the whole field. Visit each point and take a reading. The final soil result is the "
            "middle value (median) across the points, so one odd spot cannot spoil it. Five points suit a small parcel; use more for bigger land.")
    if st:
        text += f"\n\nYour parcel: {st['detail']}."
    return text


def h_passport(ctx, crop):
    wf = _d(ctx, 'workflow')
    text = ("The Land Investment Passport is a PDF summary of your parcel: location, soil, climate, suitability, "
            "enterprise plan, investment estimate and which steps are complete. Open the Passport screen to download it. "
            "Its figures are indicative, not a legal title or a loan appraisal.")
    if wf.get('stages'):
        text += f"\n\nYour parcel has {wf.get('completed', 0)} of {wf.get('total', 9)} steps complete. The passport lists what is still missing."
    return text


def h_improve(ctx, crop):
    a = _d(ctx, 'assessment')
    limiting = None
    if a.get('qualities'):
        lim = [q for q in a['qualities'] if q.get('limiting')]
        lim.sort(key=lambda q: -q['rating'])
        limiting = lim[0]['name'] if lim else None
    elif _d(ctx, 'soil') and _crop_for(ctx, crop):
        res, _ = _live(_crop_for(ctx, crop), ctx)
        limiting = res['most_limiting'] if res else None
    lines = []
    if limiting:
        lines.append(f"Your biggest weak point is {K.QUALITY_LABELS.get(limiting, limiting)}.")
        lines.append(PLAIN_LIMITING.get(limiting, ''))
    elif _d(ctx, 'soil'):
        lines.append('Your basic soil checks look fine for the crop you chose, so keep doing the good things:')
    else:
        lines.append('Add soil readings first so I can tell what to fix. In general:')
    lines.append("\nSafe steps that help almost any soil:\n• add compost or manure\n• keep the soil covered with mulch\n"
                 "• rotate crops, with a bean crop in the mix\n• make ridges across slopes to stop soil washing away")
    lines.append("\nFor lime or fertiliser, ask your extension officer for the amount (I cannot give amounts).")
    return '\n'.join(lines)


def h_symptom(ctx, crop):
    hits = _symptom_hits(ctx.get('_tokens', []))
    if not hits:
        return h_fallback(ctx, crop)
    entry = hits[0]
    lines = [f"{entry['title']}: things to check (I cannot see your crop, so this is general guidance, not a diagnosis)."]
    lines.append('\nPossible causes:')
    lines.extend('• ' + c for c in entry['causes'])
    lines.append('\nLook at:')
    lines.extend('• ' + c for c in entry['checks'])
    q = entry.get('soil')
    if q and _d(ctx, 'soil'):
        rating, note = rate_all_qualities(_soil_ns(_d(ctx, 'soil')))[q]
        if rating >= 3:
            lines.append(f"\nYour soil test shows a weak point that could play a part: {K.QUALITY_LABELS[q]}. {note}.")
    if len(hits) > 1:
        lines.append('\nYou also mentioned: ' + ', '.join(h['title'].lower() for h in hits[1:]) + '. Ask about each one if you like.')
    lines.append('\n' + K.EXTENSION_LINE)
    return '\n'.join(lines)


def h_app_map(ctx, crop):
    return ("To map a parcel: open the Map screen, tap the corners of your land in order (or use your GPS while walking the edge), "
            "fill in the names (district, sub-county, parish, village) and tap Save. AGRILAND works out the area itself and "
            "gives the parcel a code. Then plan your sampling points.")


def h_app_account(ctx, crop):
    return ("AGRILAND sign-in uses your Google account only. Tap \"Continue with Google\" on the first screen: your account is "
            "created the first time. There is no separate password to remember.")


def h_farm_tips(ctx, crop):
    return ("General good practice:\n• Weed early, when weeds are small: they steal water and food\n"
            "• Use clean, healthy seed of a variety your extension officer recommends\n"
            "• Plant when the reliable rains start\n• Dry harvested grain well before storing it to stop mould\n"
            "I cannot give seed rates or spacing for your crop: ask your extension officer.")


HANDLERS = {
    'greeting': h_greeting, 'who': h_who, 'thanks': h_thanks, 'bye': h_bye, 'next_step': h_next_step,
    'progress': h_progress, 'class_meaning': h_class_meaning, 'how_it_works': h_how_it_works,
    'crop_needs': h_crop_needs, 'crop_fit': h_crop_fit, 'best_crop': h_best_crop, 'score_why': h_score_why,
    'soil_status': h_soil_status, 'ph': h_ph, 'nutrients': h_nutrients, 'moisture': h_moisture,
    'texture': h_texture, 'depth_om': h_depth_om, 'amounts': h_amounts, 'climate': h_climate,
    'planting_time': h_planting_time, 'investment': h_investment, 'enterprise': h_enterprise,
    'soilscan': h_soilscan, 'verification': h_verification, 'sampling': h_sampling, 'passport': h_passport,
    'improve': h_improve, 'symptom': h_symptom, 'app_map': h_app_map, 'app_account': h_app_account,
    'farm_tips': h_farm_tips,
}
LIVE_DATA_INTENTS = {'crop_fit', 'best_crop', 'score_why', 'soil_status', 'improve', 'investment', 'climate',
                     'next_step', 'progress', 'planting_time'}


def h_fallback(ctx, crop):
    topics = ["your next step", "which crop suits your land", "why your score is what it is", "your soil, rainfall and investment numbers",
              "SoilScan and verified readings", "what to check when a crop looks sick"]
    return ("I did not understand that one. I can help with:\n• " + '\n• '.join(topics) +
            "\n\nTry short questions like \"What should I do next?\" or \"Is land good for rice?\". I cannot see photos or give amounts for fertiliser or sprays.")


# ---------------------------------------------------------------- suggestions
def suggestions(intent, ctx, crop):
    has_parcel = bool(_d(ctx, 'plot'))
    nxt = _d(_d(ctx, 'workflow'), 'next') or {}
    c = _crop_for(ctx, crop)
    out = []
    if has_parcel and intent not in ('next_step', 'greeting'):
        out.append('What should I do next?')
    by_stage = {'sampling': 'How many sampling points do I need?', 'soil': 'How do I connect my SoilScan?',
                'qa': 'Why is my reading not verified?', 'climate': 'What is my rainfall?',
                'suitability': 'Which crop is best for my land?', 'enterprise': 'Why is my score low?',
                'investment': 'Is it worth the investment?', 'passport': 'What is the passport?',
                'boundary': 'How do I map my parcel?'}
    follow = {
        'next_step': [by_stage.get(nxt.get('key'), 'How do I map my parcel?'), 'How far along am I?'],
        'greeting': ['What should I do next?', 'Which crop is best for my land?', 'Is my soil good?'],
        'crop_fit': ['Which crop is best for my land?', 'How do I improve my land?', 'Is it worth the investment?'],
        'best_crop': ['Why is my score low?', 'Is it worth the investment?', 'How do I improve my land?'],
        'score_why': ['How do I improve my land?', 'What does S1, S2, S3 mean?', 'Which crop is best for my land?'],
        'investment': ['Which crop is best for my land?', 'What is the passport?', 'How is the score worked out?'],
        'soil_status': ['How do I improve my land?', 'Which crop is best for my land?', 'What is soil pH?'],
        'climate': ['When should I plant?', 'Which crop is best for my land?'],
        'planting_time': ['What is my rainfall?', 'Which crop is best for my land?'],
        'symptom': ['Is my soil good?', 'How do I improve my land?'],
        'verification': ['How do I connect my SoilScan?', 'What should I do next?'],
        'soilscan': ['Why is my reading not verified?', 'How many sampling points do I need?'],
        'fallback': ['What should I do next?', 'Which crop is best for my land?', 'Is my soil good?', 'My leaves are turning yellow'],
    }.get(intent, ['Which crop is best for my land?', 'Is my soil good?', 'How is the score worked out?'])
    out += follow
    if c and intent in ('best_crop', 'crop_needs', 'fallback'):
        out.insert(1, f'Is land good for {c}?')
    seen, final = set(), []
    for s in out:
        if s not in seen and (has_parcel or s in ('How do I map my parcel?', 'What does S1, S2, S3 mean?',
                                                    'How is the score worked out?', 'What is soil pH?',
                                                    'My leaves are turning yellow', 'What is the passport?',
                                                    'How do I connect my SoilScan?')):
            seen.add(s)
            final.append(s)
    if not has_parcel and not final:
        final = ['How do I map my parcel?', 'How is the score worked out?', 'What does S1, S2, S3 mean?']
    return final[:4]


# ---------------------------------------------------------------- public API
def _history_state(ctx):
    last_intent, last_crop = None, None
    for m in reversed(ctx.get('history') or []):
        if m.get('role') == 'assistant' and last_intent is None and m.get('intent') not in (None, 'fallback'):
            last_intent = m['intent']
        if m.get('role') == 'user' and last_crop is None:
            last_crop = find_crop(m.get('content', ''))
    return last_intent, last_crop


def answer(message, context=None):
    """Answer one message. `context` carries the parcel data and recent history (see api._enrich_spora_context)."""
    ctx = dict(context or {})
    msg = (message or '').strip()[:2000]
    ctx['last_intent'], ctx['last_crop'] = _history_state(ctx)
    ctx['_tokens'] = tokens(msg)
    if not msg:
        intent, crop = 'greeting', None
    else:
        intent, crop, _ = detect(msg, ctx)
    handler = HANDLERS.get(intent, h_fallback)
    reply = handler(ctx, crop)
    if intent in LIVE_DATA_INTENTS and _d(ctx, 'plot'):
        source = 'Your parcel data in AGRILAND' + (' + AGRILAND suitability engine (live)' if intent in ('crop_fit', 'best_crop') else '')
    elif intent == 'fallback':
        source = 'SPORA'
    else:
        source = 'SPORA farm knowledge'
    return {'reply': reply, 'suggestions': suggestions(intent, ctx, crop), 'source': source,
            'intent': intent, 'web_sources': []}
