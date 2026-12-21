"""SoilGrids regional estimates compared with a parcel's soil profile.

Uses the ISRIC SoilGrids v2 REST API at rest.isric.org (the former
rest.soilgrids.org service has been paused). The API is queried with GET and
returns each layer's mean already described by a d_factor and target units.

Only pH and soil texture are cross-checked: SoilGrids does not map phosphorus
or potassium, and its total nitrogen (g/kg) is not comparable with the
plant-available nitrogen AGRILAND stores on a parcel.
"""
import json
import math

import requests
from flask import current_app

SOILGRIDS_URL = 'https://rest.isric.org/soilgrids/v2.0/properties/query'
SOURCE = 'SoilGrids regional estimate'
REGIONAL_NOTE = ('SoilGrids describes the surrounding region, not this exact parcel. '
                 'This is supporting evidence, not SoilScan or laboratory validation.')
PROPERTIES = ['phh2o', 'sand', 'silt', 'clay']
TEXTURE_REFERENCES = {
    'sand': (90, 5, 5),
    'loamy sand': (80, 10, 10),
    'sandy loam': (60, 20, 20),
    'loam': (40, 40, 20),
    'silt loam': (20, 60, 20),
    'silt': (10, 80, 10),
    'sandy clay loam': (50, 20, 30),
    'clay loam': (30, 40, 30),
    'silty clay loam': (20, 50, 30),
    'sandy clay': (50, 10, 40),
    'silty clay': (10, 50, 40),
    'clay': (20, 20, 60),
}
TEXTURE_FAMILIES = {
    'sand': 'sandy', 'loamy sand': 'sandy', 'sandy': 'sandy',
    'sandy loam': 'sandy loam', 'loam': 'loam',
    'silt': 'silt', 'silt loam': 'silt loam', 'silty loam': 'silt loam',
    'sandy clay loam': 'clay loam', 'clay loam': 'clay loam',
    'silty clay loam': 'clay loam', 'sandy clay': 'clay',
    'silty clay': 'clay', 'clay': 'clay',
}
TEXTURE_ALIASES = {'silty loam': 'silt loam', 'sandy': 'sand'}


class RegionalCheckUnavailable(Exception):
    pass


def _finite(value):
    if isinstance(value, bool):
        raise ValueError('not a number')
    number = float(value)
    if not math.isfinite(number) or number <= -990:
        raise ValueError('missing or invalid number')
    return number


def _layer_values(payload):
    """Extract {layer name: mean + d_factor} from a SoilGrids v2 response."""
    if not isinstance(payload, dict):
        return {}
    properties = payload.get('properties')
    if not isinstance(properties, dict):
        properties = {}
    layers = properties.get('layers') or payload.get('layers') or []
    if isinstance(layers, dict):
        layers = [layers]
    found = {}
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        name = layer.get('name') or layer.get('property')
        if name not in PROPERTIES:
            continue
        unit = layer.get('unit_measure') or {}
        if not isinstance(unit, dict):
            unit = {}
        try:
            d_factor = float(unit.get('d_factor') or 1)
        except (TypeError, ValueError):
            d_factor = 1.0
        if not math.isfinite(d_factor) or d_factor <= 0:
            d_factor = 1.0
        depths = layer.get('depths') or layer.get('depth') or []
        if isinstance(depths, dict):
            depths = [depths]
        for depth in depths:
            if not isinstance(depth, dict):
                continue
            values = depth.get('values') or depth.get('value') or {}
            if not isinstance(values, dict):
                continue
            raw = values.get('mean')
            if raw is None:
                raw = values.get('Q0.5')
            if raw is None:
                raw = values.get('median')
            if raw is None:
                continue
            found[name] = {'raw': raw, 'd_factor': d_factor}
            break
    return found


def _scaled_value(layer, name, lo, hi):
    value = _finite(layer['raw']) / layer['d_factor']
    if not lo <= value <= hi:
        raise ValueError(f'{name} outside a plausible range')
    return round(value, 2)


def classify_texture(sand, silt, clay):
    """Return the nearest reference soil-texture class after normalising to 100%."""
    values = [_finite(v) for v in (sand, silt, clay)]
    if any(v < 0 for v in values) or sum(values) <= 0:
        raise ValueError('texture fractions must be positive')
    total = sum(values)
    normalised = [v * 100 / total for v in values]
    return min(TEXTURE_REFERENCES,
               key=lambda name: sum((a - b) ** 2 for a, b in zip(normalised, TEXTURE_REFERENCES[name])))


def parse_soilgrids_response(payload):
    """Parse a SoilGrids v2 response, scaling each mean by its layer's d_factor.

    Values that are missing (masked urban pixels return null means) or outside
    a plausible range are skipped with a warning instead of failing the check.
    """
    layers = _layer_values(payload)
    result = {key: None for key in ('ph', 'sand', 'silt', 'clay', 'texture')}
    warnings = []
    converters = (
        ('phh2o', 'ph', 3, 10),
        ('sand', 'sand', 0, 100),
        ('silt', 'silt', 0, 100),
        ('clay', 'clay', 0, 100),
    )
    for layer_name, key, lo, hi in converters:
        if layer_name not in layers:
            continue
        try:
            result[key] = _scaled_value(layers[layer_name], key, lo, hi)
        except (TypeError, ValueError, OverflowError) as exc:
            warnings.append(f'{key}: {exc}')
    if all(result[key] is not None for key in ('sand', 'silt', 'clay')):
        try:
            result['texture'] = classify_texture(result['sand'], result['silt'], result['clay'])
        except (TypeError, ValueError, OverflowError) as exc:
            warnings.append(f'texture: {exc}')
    result['warnings'] = warnings
    return result


def fetch_soilgrids(lat, lng, http=None):
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError) as exc:
        raise RegionalCheckUnavailable('This parcel has no valid location for a regional check.') from exc
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise RegionalCheckUnavailable('This parcel has no valid location for a regional check.')
    http = http or requests
    try:
        response = http.get(SOILGRIDS_URL, params={
            'lat': round(lat, 5), 'lon': round(lng, 5),
            'property': PROPERTIES, 'depth': ['0-5cm'], 'values': ['mean'],
        }, timeout=(3, float(current_app.config.get('REGIONAL_CHECK_TIMEOUT', 10))),
            headers={'User-Agent': 'AGRILAND/1.0 (regional soil cross-check)'})
    except (requests.RequestException, OSError) as exc:
        raise RegionalCheckUnavailable('The SoilGrids service could not be reached right now.') from exc
    if response.status_code != 200:
        raise RegionalCheckUnavailable('The SoilGrids service returned an error; the regional check is unavailable.')
    try:
        payload = response.json()
    except ValueError as exc:
        raise RegionalCheckUnavailable('The SoilGrids reply could not be read.') from exc
    return parse_soilgrids_response(payload)


def _get(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _texture_name(value):
    return str(value or '').strip().lower().replace('_', ' ')


def textures_compatible(parcel, regional):
    left = TEXTURE_ALIASES.get(_texture_name(parcel), _texture_name(parcel))
    right = TEXTURE_ALIASES.get(_texture_name(regional), _texture_name(regional))
    if not left or not right:
        return 'not_available'
    if left == right:
        return 'match'
    if TEXTURE_FAMILIES.get(left, left) == TEXTURE_FAMILIES.get(right, right):
        return 'close'
    return 'mismatch'


def _comparison(field, parcel, regional, kind='number'):
    if parcel is None or regional is None:
        return {'field': field, 'parcel': parcel, 'regional': regional, 'status': 'not_available'}
    if kind == 'texture':
        status = textures_compatible(parcel, regional)
        difference = None
    else:
        difference = round(float(regional) - float(parcel), 3)
        tolerance = 0.5 if field == 'pH' else max(abs(float(parcel)) * 0.35, 1)
        status = 'match' if abs(difference) <= tolerance else 'mismatch'
    return {'field': field, 'parcel': parcel, 'regional': regional,
            'difference': difference, 'status': status}


def compare_soil(soil, regional):
    parcel_ph = _get(soil, 'ph')
    parcel_texture = _get(soil, 'texture')
    regional_ph = regional.get('ph')
    regional_texture = regional.get('texture')
    comparisons = [
        _comparison('pH', parcel_ph, regional_ph),
        _comparison('Texture', parcel_texture, regional_texture, 'texture'),
    ]
    available = [c for c in comparisons if c['status'] != 'not_available']
    if not available:
        verdict = 'inconclusive'
    elif any(c['status'] == 'mismatch' for c in available):
        verdict = 'review'
    elif all(c['status'] == 'match' for c in available):
        verdict = 'consistent'
    else:
        verdict = 'review'
    if verdict == 'consistent':
        summary = 'The available regional estimates are consistent with the parcel profile.'
    elif verdict == 'review':
        summary = 'One or more regional estimates differ from the parcel profile; review the result.'
    else:
        summary = 'There is not enough matching parcel and regional data for a verdict.'
    return {
        'status': 'completed', 'verdict': verdict, 'source': SOURCE,
        'summary': summary, 'note': REGIONAL_NOTE, 'comparisons': comparisons,
        'parcel': {'ph': parcel_ph, 'texture': parcel_texture},
        'regional': {k: v for k, v in regional.items() if k in
                     ('ph', 'sand', 'silt', 'clay', 'texture')},
        'warnings': regional.get('warnings') or [],
    }


def unavailable_result(message, soil=None):
    return {
        'status': 'unavailable', 'verdict': 'inconclusive', 'source': SOURCE,
        'summary': message or 'The regional cross-check is unavailable.',
        'note': REGIONAL_NOTE, 'comparisons': [],
        'parcel': {'ph': _get(soil, 'ph'), 'texture': _get(soil, 'texture')},
        'regional': {}, 'warnings': [],
    }


def cross_check(plot, soil, http=None):
    try:
        regional = fetch_soilgrids(_get(plot, 'center_lat'), _get(plot, 'center_lng'), http=http)
        if not any(regional.get(key) is not None for key in ('ph', 'sand', 'silt', 'clay', 'texture')):
            return unavailable_result(
                'SoilGrids returned no usable values for this location (urban areas are often masked); '
                'the regional check is unavailable.', soil)
        return compare_soil(soil, regional)
    except RegionalCheckUnavailable as exc:
        return unavailable_result(str(exc), soil)
    except (TypeError, ValueError, KeyError, requests.RequestException) as exc:
        return unavailable_result('The SoilGrids reply was not usable; the regional check is unavailable.', soil)


def regional_check_json(row):
    if row is None:
        return None
    try:
        result = json.loads(row.result_json or '{}')
    except (TypeError, ValueError):
        result = {}
    if not isinstance(result, dict):
        result = {}
    result.update({
        'id': row.id, 'plot_id': row.plot_id, 'assessment_id': row.assessment_id,
        'status': row.status, 'verdict': row.verdict, 'source': row.source,
        'created_at': row.created_at.isoformat() if row.created_at else None,
    })
    return result
