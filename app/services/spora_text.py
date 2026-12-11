"""Text understanding for SPORA without any external AI.

Everything is matched on WHOLE WORDS (after a light stem), never on fragments: "elephant" does not
contain "ph", "training" does not contain "rain". Crop names tolerate small typos ("casava").
"""
import re
from difflib import get_close_matches

_WORD = re.compile(r"[a-z0-9]+")

# Crop name (as written by farmers) -> crop key used by the suitability engine
CROP_ALIASES = {
    'maize': 'Maize', 'corn': 'Maize', 'maiz': 'Maize',
    'rice': 'Rice', 'paddy': 'Rice',
    'soybean': 'Soybeans', 'soya': 'Soybeans', 'soy': 'Soybeans', 'soyabean': 'Soybeans',
    'bean': 'Beans', 'beans': 'Beans', 'kidney': 'Beans',
    'coffee': 'Robusta Coffee', 'robusta': 'Robusta Coffee', 'kawa': 'Robusta Coffee',
    'wheat': 'Wheat',
    'cassava': 'Cassava', 'manioc': 'Cassava', 'casava': 'Cassava', 'muhogo': 'Cassava',
}


def normalize(text):
    return ' '.join(_WORD.findall((text or '').lower()))


def stem(word):
    """Very light stemming: plural -s / -es / -ies and -ing, so "beans" ~ "bean", "planting" ~ "plant"."""
    w = word
    if len(w) > 4 and w.endswith('ies'):
        return w[:-3] + 'y'
    if len(w) > 5 and w.endswith('ing'):
        w = w[:-3]
        return w[:-1] if len(w) > 3 and w[-1] == w[-2] else w
    if len(w) > 4 and w.endswith('es') and w[-3] in 'sxz':
        return w[:-2]
    if len(w) > 3 and w.endswith('s') and not w.endswith('ss') and not w.endswith('us'):
        return w[:-1]
    return w


def tokens(text):
    """Stemmed word list of a message."""
    return [stem(w) for w in _WORD.findall((text or '').lower())]


def has_phrase(token_list, phrase):
    """True if the (already stemmed) words of `phrase` appear next to each other, in order."""
    words = [stem(w) for w in phrase.split()]
    n = len(words)
    return n > 0 and any(token_list[i:i + n] == words for i in range(len(token_list) - n + 1))


def find_crop(text):
    """The crop a message talks about (engine key) or None. Whole words, with typo tolerance."""
    words = _WORD.findall((text or '').lower())
    for w in words:
        if w in CROP_ALIASES:
            return CROP_ALIASES[w]
    for w in words:                                  # plural / light variants: "soybeans", "cassavas"
        if stem(w) in CROP_ALIASES:
            return CROP_ALIASES[stem(w)]
    for w in words:                                  # typos: "cassvaa", "robusta" misspelt
        if len(w) >= 5:
            close = get_close_matches(w, [k for k in CROP_ALIASES if len(k) >= 5], n=1, cutoff=0.84)
            if close:
                return CROP_ALIASES[close[0]]
    return None


def score(token_list, spec):
    """Score one intent: each matching word counts 1, each matching phrase counts 3."""
    total = 0
    for w in spec.get('words', ()):
        if stem(w) in token_list:
            total += 1
    for p in spec.get('phrases', ()):
        if has_phrase(token_list, p):
            total += 3
    return total
