"""FAO-style land qualities suitability – thresholds from app/data/suitability_thresholds.json."""
import json
import os
from functools import lru_cache

@lru_cache(maxsize=1)
def load_thresholds():
    path = os.path.join(os.path.dirname(__file__), '..', 'data', 'suitability_thresholds.json')
    path = os.path.abspath(path)
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {"last_reviewed": "unknown", "disclaimer": "Indicative only."}


@lru_cache(maxsize=1)
def load_crop_climate():
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'crop_climate.json'))
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f).get('crops', {})
    except Exception:
        return {}


"""
FAO (1983) Land Qualities suitability engine – worldwide.
Final class is driven by Land Qualities matched to Land Use Requirements.
"""

# Rating: 1 = highly favourable … 4 = unfavourable / limiting

def rate_moisture(soil):
    if soil is None or soil.moisture is None:
        return 3, 'Moisture data missing'
    m = soil.moisture
    if m >= 20: return 1, f'Good moisture ({m}%)'
    if m >= 15: return 2, f'Moderate moisture ({m}%)'
    if m >= 10: return 3, f'Marginal moisture ({m}%)'
    return 4, f'Low moisture ({m}%)'


def rate_nutrients(soil):
    if soil is None:
        return 3, 'Nutrient data missing'
    score, notes = 0, []
    if soil.nitrogen is not None:
        if soil.nitrogen >= 25: score += 2
        elif soil.nitrogen >= 15: score += 1
        else: notes.append('Low N')
    if soil.phosphorus is not None:
        if soil.phosphorus >= 20: score += 2
        elif soil.phosphorus >= 12: score += 1
        else: notes.append('Low P')
    if soil.potassium is not None:
        if soil.potassium >= 100: score += 2
        elif soil.potassium >= 70: score += 1
        else: notes.append('Low K')
    if getattr(soil, "organic_matter", None) is not None and soil.organic_matter >= 3:
        score += 1
    if score >= 5: return 1, 'High nutrient status'
    if score >= 3: return 2, 'Moderate nutrients' + ('; ' + ', '.join(notes) if notes else '')
    if score >= 1: return 3, 'Low nutrients' + ('; ' + ', '.join(notes) if notes else '')
    return 4, 'Very low nutrients'


def rate_rooting(soil):
    if soil is None or not soil.texture:
        return 3, 'Texture data missing'
    t = soil.texture.lower()
    if t in ('loam', 'clay loam', 'sandy loam'): return 1, f'Favourable texture ({soil.texture})'
    if t in ('clay', 'silty loam'): return 2, f'Moderately favourable ({soil.texture})'
    if t in ('sandy', 'silt'): return 3, f'Marginal texture ({soil.texture})'
    return 4, f'Unfavourable texture ({soil.texture})'


def rate_oxygen(soil):
    """Drainage / oxygen availability."""
    if soil and soil.drainage:
        d = soil.drainage.lower()
        if 'well' in d: return 1, 'Well drained'
        if 'moderate' in d: return 2, 'Moderately drained'
        if 'poor' in d: return 3, 'Poorly drained'
    if soil and soil.texture:
        t = soil.texture.lower()
        if t in ('sandy', 'sandy loam', 'loam'): return 1, 'Well drained (texture)'
        if t in ('clay loam',): return 2, 'Moderately drained (texture)'
        if t == 'clay': return 3, 'Somewhat poorly drained (clay)'
    return 3, 'Drainage uncertain'


def rate_reaction(soil):
    if soil is None or soil.ph is None:
        return 3, 'pH data missing'
    ph = soil.ph
    if 5.5 <= ph <= 7.0: return 1, f'Optimal pH ({ph})'
    if 5.0 <= ph < 5.5 or 7.0 < ph <= 7.5: return 2, f'Moderately suitable pH ({ph})'
    if 4.5 <= ph < 5.0 or 7.5 < ph <= 8.0: return 3, f'Marginal pH ({ph})'
    return 4, f'Limiting pH ({ph})'


def rate_erosion(soil):
    if soil is None or not soil.texture:
        return 2, 'Erosion risk moderate (limited data)'
    t = soil.texture.lower()
    if t in ('clay', 'clay loam'): return 1, 'Lower erosion risk'
    if t in ('loam', 'silty loam'): return 2, 'Moderate erosion risk'
    return 3, 'Higher erosion risk (lighter texture)'


def rate_rainfall(crop, climate):
    """Annual rainfall against the crop's window. Returns None when rainfall is not known."""
    rain = getattr(climate, 'avg_annual_rainfall_mm', None) if climate is not None else None
    cfg = load_crop_climate().get(crop)
    if rain is None or not cfg:
        return None
    lo, hi = cfg['min_rainfall_mm'], cfg['max_rainfall_mm']
    if lo <= rain <= hi:
        return 1, f'Rainfall {rain:.0f} mm/yr is within the {lo}-{hi} mm window'
    if rain < lo:
        ratio, side = rain / lo, f'below the {lo} mm minimum'
    else:
        ratio, side = hi / rain, f'above the {hi} mm maximum'
    if ratio >= 0.8: return 2, f'Rainfall {rain:.0f} mm/yr is slightly {side}'
    if ratio >= 0.6: return 3, f'Rainfall {rain:.0f} mm/yr is {side}'
    return 4, f'Rainfall {rain:.0f} mm/yr is far {side}'


def rate_depth(crop, soil):
    """Soil depth against the crop's minimum rooting depth. Returns None when depth is not known."""
    depth = getattr(soil, 'soil_depth_cm', None) if soil is not None else None
    cfg = load_crop_climate().get(crop)
    if depth is None or not cfg:
        return None
    need = cfg['min_depth_cm']
    if depth >= need: return 1, f'Soil depth {depth:.0f} cm meets the {need} cm needed'
    ratio = depth / need
    if ratio >= 0.8: return 2, f'Soil depth {depth:.0f} cm is slightly under the {need} cm needed'
    if ratio >= 0.6: return 3, f'Soil depth {depth:.0f} cm is under the {need} cm needed'
    return 4, f'Soil depth {depth:.0f} cm is far under the {need} cm needed'


def rate_all_qualities(soil):
    return {
        'moisture_availability': rate_moisture(soil),
        'nutrient_availability': rate_nutrients(soil),
        'rooting_conditions': rate_rooting(soil),
        'oxygen_availability': rate_oxygen(soil),
        'soil_reaction': rate_reaction(soil),
        'erosion_hazard': rate_erosion(soil),
    }


# Max acceptable rating per quality for each crop (Land Use Requirements)
CROP_REQUIREMENTS = {
    'Maize': {
        'moisture_availability': 2, 'nutrient_availability': 2,
        'rooting_conditions': 2, 'oxygen_availability': 2,
        'soil_reaction': 2, 'erosion_hazard': 3,
        'rainfall_adequacy': 2, 'rooting_depth': 2,
    },
    'Soybeans': {
        'moisture_availability': 2, 'nutrient_availability': 2,
        'rooting_conditions': 2, 'oxygen_availability': 2,
        'soil_reaction': 2, 'erosion_hazard': 3,
        'rainfall_adequacy': 2, 'rooting_depth': 2,
    },
    'Beans': {
        'moisture_availability': 2, 'nutrient_availability': 2,
        'rooting_conditions': 2, 'oxygen_availability': 2,
        'soil_reaction': 2, 'erosion_hazard': 3,
        'rainfall_adequacy': 2, 'rooting_depth': 2,
    },
    'Rice': {
        'moisture_availability': 1, 'nutrient_availability': 2,
        'rooting_conditions': 2, 'oxygen_availability': 3,
        'soil_reaction': 2, 'erosion_hazard': 3,
        'rainfall_adequacy': 2, 'rooting_depth': 2,
    },
    'Robusta Coffee': {
        'moisture_availability': 2, 'nutrient_availability': 2,
        'rooting_conditions': 1, 'oxygen_availability': 2,
        'soil_reaction': 2, 'erosion_hazard': 2,
        'rainfall_adequacy': 2, 'rooting_depth': 1,
    },
    'Wheat': {
        'moisture_availability': 2, 'nutrient_availability': 2,
        'rooting_conditions': 2, 'oxygen_availability': 2,
        'soil_reaction': 2, 'erosion_hazard': 3,
        'rainfall_adequacy': 2, 'rooting_depth': 2,
    },
    'Cassava': {
        'moisture_availability': 3, 'nutrient_availability': 3,
        'rooting_conditions': 2, 'oxygen_availability': 2,
        'soil_reaction': 3, 'erosion_hazard': 3,
        'rainfall_adequacy': 3, 'rooting_depth': 3,
    },
}


def evaluate_suitability(crop, soil, climate=None):
    """
    Returns dict:
      suitability_class, score, qualities, most_limiting, recommendations
    """
    if crop not in CROP_REQUIREMENTS:
        crop = 'Maize'
    if soil is None:
        return {
            'suitability_class': None, 'score': None, 'insufficient_data': True,
            'qualities': {}, 'most_limiting': None,
            'recommendations': 'No soil data. Collect SoilScan or lab readings first.',
            'method': 'FAO Land Qualities'
        }

    qualities = rate_all_qualities(soil)
    optional = {'rainfall_adequacy': rate_rainfall(crop, climate), 'rooting_depth': rate_depth(crop, soil)}
    missing_optional = [k for k, v in optional.items() if v is None]
    qualities.update({k: v for k, v in optional.items() if v is not None})
    reqs = CROP_REQUIREMENTS[crop]
    limiting_rating = 1
    limiting_name = None
    details = {}

    for name, (rating, note) in qualities.items():
        req = reqs.get(name, 3)
        details[name] = {
            'rating': rating, 'note': note,
            'requirement': req, 'limiting': rating > req
        }
        if rating > req and rating > limiting_rating:
            limiting_rating = rating
            limiting_name = name

    if limiting_rating == 1:
        klass, score = 'S1', 92
    elif limiting_rating == 2:
        klass, score = 'S2', 72
    elif limiting_rating == 3:
        klass, score = 'S3', 48
    else:
        klass, score = 'N', 18

    good = sum(1 for d in details.values() if d['rating'] == 1)
    score = min(100, score + good * 2)

    recs = []
    for name, d in details.items():
        if d['limiting']:
            recs.append(f"{name.replace('_', ' ').title()}: {d['note']}")
    recommendations = '; '.join(recs) if recs else 'No major quality limitations detected.'

    labels = {'rainfall_adequacy': 'rainfall', 'rooting_depth': 'soil depth'}
    coverage = f'{len(details)} of 8 land qualities rated'
    if missing_optional:
        coverage += ' (not available: ' + ', '.join(labels[k] for k in missing_optional) + ')'
        recommendations += (' Add ' + ' and '.join(labels[k] for k in missing_optional) +
                            ' to make this assessment more complete.')
    cfg = load_crop_climate().get(crop, {})
    unreviewed = (not cfg.get('reviewed', True)) and any(k in details for k in ('rainfall_adequacy', 'rooting_depth'))

    return {
        'suitability_class': klass,
        'score': score,
        'qualities': details,
        'most_limiting': limiting_name,
        'recommendations': recommendations,
        'coverage': coverage,
        'missing_factors': missing_optional,
        'unreviewed_ranges': unreviewed,
        'method': 'FAO Land Qualities (most limiting factor)'
    }


PLAIN_LIMITING = {
    'moisture_availability': 'Water in the soil is the main weak point. Mulch, harvest rain, or choose a crop that needs less water.',
    'nutrient_availability': 'Plant food (N, P or K) is low. Add compost and the fertiliser that is weakest.',
    'rooting_conditions': 'Roots may struggle (texture or depth). Add organic matter and avoid working wet clay hard.',
    'oxygen_availability': 'Drainage is weak. Water sits too long. Raise beds or avoid waterlogged spots.',
    'soil_reaction': 'pH is off (too acid or too alkaline). Use lime if acid, or more compost if alkaline.',
    'erosion_hazard': 'Soil can wash away easily. Keep cover, plant on contours, reduce bare ground.',
    'rainfall_adequacy': 'Rainfall is outside what this crop needs. Plan irrigation or water harvesting, or choose a crop that fits the rainfall.',
    'rooting_depth': 'The soil is shallower than this crop needs. Choose a shallow-rooted crop or build up the soil with deep organic matter.',
}


def plain_limiting_message(limiting_key, suitability_class=None):
    cfg = load_thresholds()
    key = (limiting_key or '').replace(' ', '_').lower()
    msg = PLAIN_LIMITING.get(key) or PLAIN_LIMITING.get(limiting_key) or (
        f'Main limitation: {limiting_key or "not identified"}.'
    )
    if suitability_class == 'S1':
        return 'Land is strong for this crop. ' + msg
    if suitability_class == 'N':
        return 'Not suitable for this crop until the land is improved. ' + msg
    return msg


def attach_config_meta(result):
    cfg = load_thresholds()
    result = dict(result or {})
    result['last_reviewed'] = cfg.get('last_reviewed')
    result['disclaimer'] = cfg.get('disclaimer') or result.get('disclaimer')
    return result
