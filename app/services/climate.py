"""Climate for a parcel, from its location.

Data source: NASA POWER "climatology" (long-term monthly averages of rainfall and temperature, no
API key). It is a satellite/reanalysis product on a grid of roughly 55 km, so it describes the
REGION around the parcel, not the parcel itself; values typed in by the user are always kept in
preference (they know their land).

Rules, following the AGRILAND Master Package:
  * nothing is ever estimated, defaulted or guessed: if the dataset cannot be fetched or does not
    pass the checks below, the climate stays 'Not available';
  * every value carries its source label;
  * values entered by the user are never overwritten unless the user explicitly asks.
"""
import math

import requests
from flask import current_app

from app import db
from app.models.sampling import ClimateData
from app.utils import utcnow

POWER_URL = 'https://power.larc.nasa.gov/api/temporal/climatology/point'
SOURCE_NONE = 'Not available'
SOURCE_ENTERED = 'Entered by user'
SOURCE_POWER = 'NASA POWER long-term average (about 55 km grid)'
SOURCE_MIXED = 'Mixed (NASA POWER + entered by user)'
USER_SOURCES = (SOURCE_ENTERED, SOURCE_MIXED)

MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC']
MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
DAYS = [31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
WET_MONTH_MM = 50.0            # a month with at least this much rain counts as "rainy"
FILL_VALUE_LIMIT = -990        # POWER marks missing data as -999


class ClimateUnavailable(Exception):
    """The dataset could not be obtained or did not pass the checks (message is safe to show)."""


def _num(value, what):
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ClimateUnavailable(f'The climate service returned no {what}.')
    if math.isnan(x) or math.isinf(x) or x <= FILL_VALUE_LIMIT:
        raise ClimateUnavailable(f'The climate service has no {what} for this location.')
    return x


def _longest_dry_run(monthly_mm):
    """Longest run of consecutive months under WET_MONTH_MM (the year is treated as a circle)."""
    dry = [m < WET_MONTH_MM for m in monthly_mm]
    if all(dry):
        return 12
    best = run = 0
    for flag in dry + dry:                 # twice, so a dry spell across December/January is counted
        run = run + 1 if flag else 0
        best = max(best, run)
    return min(best, 12)


def parse_power_response(payload):
    """Turn a POWER climatology JSON reply into our values. Raises ClimateUnavailable on anything odd."""
    try:
        params = payload['properties']['parameter']
        rain, temp = params['PRECTOTCORR'], params['T2M']
    except (KeyError, TypeError):
        raise ClimateUnavailable('The climate service reply was not in the expected format.')

    daily = [_num(rain.get(m), 'rainfall') for m in MONTHS]           # mean mm per day for each month
    monthly_mm = [d * n for d, n in zip(daily, DAYS)]
    annual_mm = sum(monthly_mm)
    # cross-check against the dataset's own annual figure: catches a unit change on their side
    ann = _num(rain.get('ANN'), 'annual rainfall') * 365.25
    if ann <= 0 and annual_mm <= 0:
        pass
    elif abs(annual_mm - ann) > 0.15 * max(ann, annual_mm, 1.0):
        raise ClimateUnavailable('The rainfall figures from the climate service were inconsistent, so they were not used.')
    if min(daily) < 0 or not (0 <= annual_mm <= 12000):
        raise ClimateUnavailable('The rainfall figures from the climate service were outside a realistic range.')

    out = {'avg_annual_rainfall_mm': round(annual_mm), 'avg_temp_c': round(_num(temp.get('ANN'), 'temperature'), 1)}
    for key, name in (('T2M_MAX', 'avg_max_temp_c'), ('T2M_MIN', 'avg_min_temp_c')):
        try:
            out[name] = round(_num(params[key].get('ANN'), key), 1)
        except (KeyError, AttributeError, ClimateUnavailable):
            out[name] = None
    for v in (out['avg_temp_c'], out['avg_max_temp_c'], out['avg_min_temp_c']):
        if v is not None and not (-40 <= v <= 60):
            raise ClimateUnavailable('The temperature figures from the climate service were outside a realistic range.')
    out['rainy_season_months'] = ', '.join(n for n, mm in zip(MONTH_NAMES, monthly_mm) if mm >= WET_MONTH_MM) or None
    out['dry_season_months'] = _longest_dry_run(monthly_mm)
    out['monthly_rain_mm'] = [round(m) for m in monthly_mm]
    return out


def fetch_power_climatology(lat, lng, http=None):
    """Ask NASA POWER for the long-term climate at a point. Raises ClimateUnavailable on any failure."""
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ClimateUnavailable('This parcel has no valid location.')
    http = http or requests
    try:
        resp = http.get(POWER_URL, params={
            'parameters': 'PRECTOTCORR,T2M,T2M_MAX,T2M_MIN', 'community': 'AG', 'format': 'JSON',
            'latitude': f'{lat:.3f}', 'longitude': f'{lng:.3f}'},
            timeout=(4, 12), headers={'User-Agent': 'AGRILAND/1.0 (land suitability tool)'})
    except requests.RequestException:
        raise ClimateUnavailable('The climate service could not be reached right now.')
    if resp.status_code != 200:
        raise ClimateUnavailable(f'The climate service answered with an error ({resp.status_code}).')
    try:
        payload = resp.json()
    except ValueError:
        raise ClimateUnavailable('The climate service reply could not be read.')
    return parse_power_response(payload)


def get_row(plot_id):
    return ClimateData.query.filter_by(plot_id=plot_id).first()


def has_values(row):
    return bool(row and (row.avg_annual_rainfall_mm is not None or row.avg_temp_c is not None))


def climate_json(row):
    if row is None:
        return {'avg_annual_rainfall_mm': None, 'avg_temp_c': None, 'avg_min_temp_c': None, 'avg_max_temp_c': None,
                'rainy_season_months': None, 'dry_season_months': None, 'source': SOURCE_NONE,
                'automatic': False, 'fetched_at': None, 'checked_at': None}
    iso = lambda d: d.isoformat() + 'Z' if d else None
    return {'avg_annual_rainfall_mm': row.avg_annual_rainfall_mm, 'avg_temp_c': row.avg_temp_c,
            'avg_min_temp_c': row.avg_min_temp_c, 'avg_max_temp_c': row.avg_max_temp_c,
            'rainy_season_months': row.rainy_season_months, 'dry_season_months': row.dry_season_months,
            'source': row.source or SOURCE_NONE, 'automatic': row.source == SOURCE_POWER,
            'fetched_at': iso(row.fetched_at), 'checked_at': iso(row.checked_at)}


def autofill_climate(plot, overwrite=False):
    """Fill the parcel's climate from its location.

    Returns (status, row, message); status is one of
      'filled'        values stored from the dataset
      'kept_entered'  the user's own values exist and `overwrite` is False (nothing changed)
      'unavailable'   the dataset could not be used (climate left as it was / Not available)
      'disabled'      switched off by CLIMATE_AUTOFILL
    """
    cfg = current_app.config
    row = get_row(plot.id)
    if not cfg.get('CLIMATE_AUTOFILL', True):
        return 'disabled', row, 'Automatic climate is switched off on this server.'
    if row is not None and row.source in USER_SOURCES and has_values(row) and not overwrite:
        return 'kept_entered', row, 'Values you entered are kept.'
    try:
        data = fetch_power_climatology(plot.center_lat, plot.center_lng)
    except ClimateUnavailable as exc:
        if row is None:
            row = ClimateData(plot_id=plot.id, source=SOURCE_NONE)
            db.session.add(row)
        row.checked_at = utcnow()
        db.session.commit()
        return 'unavailable', row, str(exc)

    if row is None:
        row = ClimateData(plot_id=plot.id)
        db.session.add(row)
    for field in ('avg_annual_rainfall_mm', 'avg_temp_c', 'avg_min_temp_c', 'avg_max_temp_c',
                  'rainy_season_months', 'dry_season_months'):
        setattr(row, field, data[field])
    now = utcnow()
    row.source, row.source_lat, row.source_lng = SOURCE_POWER, plot.center_lat, plot.center_lng
    row.fetched_at = row.checked_at = now
    db.session.commit()
    return 'filled', row, 'Climate filled from the parcel location.'


def ensure_climate(plot):
    """Called before an assessment: if the parcel still has no rainfall, try once (not more often than
    every CLIMATE_RETRY_HOURS). Never raises and never overwrites anything."""
    from datetime import timedelta
    row = get_row(plot.id)
    if row is not None and row.avg_annual_rainfall_mm is not None:
        return row
    wait = timedelta(hours=current_app.config.get('CLIMATE_RETRY_HOURS', 6))
    if row is not None and row.checked_at and utcnow() - row.checked_at < wait:
        return row
    try:
        return autofill_climate(plot)[1]
    except Exception:                       # the assessment must never fail because of the climate lookup
        db.session.rollback()
        return get_row(plot.id)
