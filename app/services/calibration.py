"""SoilScan calibration: parameters, least-squares fit, verification and the
'is this device allowed to send readings?' check."""
import json
import secrets

from app.utils import utcnow
from datetime import timedelta

DEFAULT_VALID_DAYS = 30
MIN_VERIFY_POINTS = 2        # fresh standards needed per parameter before a result can be given
EPS = 1e-9

# Parameter keys are the names the SoilScan firmware uses in its upload.
#   cmd/raw = reading commands (corrected / raw), dev = key in the device's CALGET reply,
#   set = name used by CALSET.
PARAMS = {
    'ph': dict(label='pH', unit='', raw='RAW PH', cmd='PH', dev='ph', set='PH', default_tol=0.05, lo=0, hi=14,
               presets=[4.01, 6.86, 7.00, 9.18, 10.01], min_points=2, rec_points=3,
               hint='Fresh pH buffers: 4.01, 7.00 and 10.01 to calibrate; 6.86 / 9.18 to check. Use the value printed for the actual temperature.'),
    'ec_ds_m': dict(label='EC', unit='dS/m', raw='RAW EC', cmd='EC', dev='ec', set='EC', default_tol=0.05, lo=0, hi=200,
                    presets=[0.084, 1.413, 12.88], min_points=2, rec_points=2,
                    hint='Conductivity standards 0.084, 1.413 and 12.88 dS/m (at 25 C).'),
    'moisture_pct': dict(label='Moisture', unit='%', raw='RAW MOISTURE', cmd='MOISTURE', dev='moisture', set='MOISTURE',
                         default_tol=0.5, lo=0, hi=100, presets=[0], min_points=2, rec_points=2,
                         hint='No universal standard: use oven-dry sand (0 %) and samples with a known water content.'),
    'nitrate_n_ppm': dict(label='Nitrate-N', unit='ppm', raw='RAW NPK', cmd='NPK', dev='n', set='N', default_tol=5.0,
                          lo=0, hi=100000, presets=[], min_points=2, rec_points=2,
                          hint='Multi-nutrient standard solutions with known N, P and K.'),
    'phosphorus_ppm': dict(label='Phosphorus', unit='ppm', raw='RAW NPK', cmd='NPK', dev='p', set='P', default_tol=5.0,
                           lo=0, hi=100000, presets=[], min_points=2, rec_points=2, hint=''),
    'potassium_ppm': dict(label='Potassium', unit='ppm', raw='RAW NPK', cmd='NPK', dev='k', set='K', default_tol=5.0,
                          lo=0, hi=100000, presets=[], min_points=2, rec_points=2, hint=''),
}
NPK_KEYS = ['nitrate_n_ppm', 'phosphorus_ppm', 'potassium_ppm']
CHOICES = {'ph': ['ph'], 'ec_ds_m': ['ec_ds_m'], 'moisture_pct': ['moisture_pct'], 'npk': NPK_KEYS}


class CalibrationError(Exception):
    pass


def loads(text, default):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def expand_choices(choices):
    keys = []
    for c in choices or []:
        for k in CHOICES.get(c, []):
            if k not in keys:
                keys.append(k)
    return keys


def new_token():
    return secrets.token_hex(4)


def fit_linear(pairs):
    """Least squares line corrected = gain * raw + offset through (raw, reference) pairs."""
    pairs = [(float(r), float(ref)) for r, ref in pairs]
    if len({round(ref, 6) for _r, ref in pairs}) < 2:
        raise CalibrationError('Measure at least two different standards.')
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    n = len(pairs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-12:
        raise CalibrationError('The sensor gave the same raw reading for different standards. Check the probe and connection.')
    gain = sum((x - mx) * (y - my) for x, y in pairs) / sxx
    if not (0.05 <= abs(gain) <= 20):
        raise CalibrationError(f'The sensor response looks wrong (gain {gain:.3f}). Check the probe and the standards.')
    offset = my - gain * mx
    resid = [abs(y - (gain * x + offset)) for x, y in pairs]
    return {'gain': round(gain, 6), 'offset': round(offset, 6), 'max_residual': round(max(resid), 4)}


def evaluate(points_by_param, tolerances, params):
    """Compare corrected readings of fresh standards with their known values."""
    out, overall = {}, True
    for key in params:
        pts = points_by_param.get(key, [])
        tol = float(tolerances[key])
        errors = [round(p.measured_value - p.reference_value, 4) for p in pts]
        max_err = max((abs(e) for e in errors), default=None)
        passed = len(pts) >= MIN_VERIFY_POINTS and max_err is not None and max_err <= tol + EPS
        note = '' if len(pts) >= MIN_VERIFY_POINTS else f'needs at least {MIN_VERIFY_POINTS} check points'
        out[key] = {'tolerance': tol, 'n': len(pts), 'errors': errors, 'max_error': max_err,
                    'passed': passed, 'note': note}
        overall = overall and passed
    return {'passed': overall, 'params': out}


def echo_matches(coefficients, echo, token):
    """Did the device really store what we sent? `echo` is the device's CALGET reply."""
    if not isinstance(echo, dict) or str(echo.get('token', '')).lower() != str(token).lower():
        return False
    for key, c in coefficients.items():
        pair = echo.get(PARAMS[key]['dev'])
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
            return False
        try:
            g, o = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            return False
        if abs(g - c['gain']) > 1e-3 * max(1.0, abs(c['gain'])) or abs(o - c['offset']) > 1e-3 * max(1.0, abs(c['offset'])):
            return False
    return True


def commands_for(coefficients, token):
    """The lines to send to the device (serial monitor / Bluetooth) to store a correction."""
    cmds = [f"CALSET {PARAMS[k]['set']} {c['gain']} {c['offset']}" for k, c in coefficients.items()]
    return cmds + [f'CALTOKEN {token}', 'CALGET']


# ---------------------------------------------------------------- state / gating
def device_state(device, now=None):
    """Summary for badges: Calibrated / Expires soon / Expired / Not calibrated."""
    from app.models.calibration import SoilScanCalibration
    now = now or utcnow()
    passed = (SoilScanCalibration.query.filter_by(device_id=device.id, status='Passed')
              .order_by(SoilScanCalibration.completed_at.desc()).first())
    active = (SoilScanCalibration.query.filter(SoilScanCalibration.device_id == device.id,
                                               SoilScanCalibration.status.in_(['Calibrating', 'Verifying'])).first())
    base = {'calibration': passed, 'in_progress': active}
    if passed and passed.valid_until and passed.valid_until > now:
        days = (passed.valid_until - now).days
        return {**base, 'state': 'Calibrated' if days > 3 else 'Expires soon', 'ok': True,
                'valid_until': passed.valid_until, 'days_left': days}
    if passed:
        return {**base, 'state': 'Expired', 'ok': False, 'valid_until': passed.valid_until, 'days_left': 0}
    return {**base, 'state': 'Not calibrated', 'ok': False, 'valid_until': None, 'days_left': 0}


def check_device_token(device, token, now=None):
    """May this device send readings? It must report the token of a Passed, unexpired calibration.
    Returns (ok, reason, calibration_row)."""
    from app.models.calibration import SoilScanCalibration
    now = now or utcnow()
    if device is None:
        return False, 'This SoilScan is not registered.', None
    if not token:
        return False, 'This SoilScan reports no calibration. Ask an admin to calibrate it first.', None
    cal = (SoilScanCalibration.query.filter_by(device_id=device.id, status='Passed', token=str(token).lower())
           .order_by(SoilScanCalibration.completed_at.desc()).first())
    if not cal:
        return False, ('The calibration stored on this SoilScan is not a certified one (or it was replaced). '
                       'Ask an admin to calibrate it.'), None
    if not cal.valid_until or cal.valid_until <= now:
        return False, f'The calibration of this SoilScan expired on {cal.valid_until:%Y-%m-%d}. Ask an admin to recalibrate it.', cal
    return True, 'OK', cal


def valid_until_from(now, days):
    return now + timedelta(days=int(days or DEFAULT_VALID_DAYS))
