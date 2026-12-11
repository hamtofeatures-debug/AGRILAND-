"""
Security helpers: auth decorators, ownership, CSRF, rate limiting,
security headers and input validation.
"""
import hmac
import math
import re
import secrets
import time
from functools import wraps

from flask import jsonify, request, session, current_app
from flask_login import current_user

# ----------------------------------------------------------------------------
# Responses / decorators
# ----------------------------------------------------------------------------

def json_error(status, error, message):
    return jsonify({'success': False, 'error': error, 'message': message}), status


def login_required_json(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return json_error(401, 'login_required', 'Create an account or log in to use AGRILAND.')
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    """Single pattern for admin-only routes: 401 if anonymous, 403 if not admin."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return json_error(401, 'login_required', 'Create an account or log in to use AGRILAND.')
        if not getattr(current_user, 'is_admin', False):
            return json_error(403, 'forbidden', 'Admin access only.')
        return fn(*args, **kwargs)
    return wrapper


# ----------------------------------------------------------------------------
# Ownership
# ----------------------------------------------------------------------------

def get_owned_plot(plot_id):
    """
    Return (plot, None) if the current user owns the plot (admins may access any),
    else (None, error_response). Missing and foreign plots both give 404 so IDs
    cannot be probed. Legacy plots without an owner are admin-only.
    """
    from app import db
    from app.models.land import Plot
    if not current_user.is_authenticated:
        return None, json_error(401, 'login_required', 'Log in required.')
    plot = db.session.get(Plot, plot_id)
    if plot is None:
        return None, json_error(404, 'not_found', 'Parcel not found.')
    if current_user.is_admin:
        return plot, None
    if plot.user_id is None or plot.user_id != current_user.id:
        return None, json_error(404, 'not_found', 'Parcel not found.')
    return plot, None


def plots_query_for_user():
    """The current user's own plots (admins see all)."""
    from app.models.land import Plot
    if not current_user.is_authenticated:
        return Plot.query.filter(Plot.id == -1)
    if current_user.is_admin:
        return Plot.query
    return Plot.query.filter_by(user_id=current_user.id)


def owned_plot_ids():
    return [pid for (pid,) in plots_query_for_user().with_entities(_plot_id_col()).all()]


def _plot_id_col():
    from app.models.land import Plot
    return Plot.id


def latest_usable_soil(plot_id):
    """Soil profile for the parcel: median over its sampling points, usable readings only."""
    from app.services.soil_aggregate import plot_soil
    return plot_soil(plot_id)


def get_owned_point(point_id, plot=None):
    """Return a SamplingPoint the current user may use (optionally it must belong to `plot`), or None."""
    from app import db
    from app.models.sampling import SamplingPoint
    try:
        point = db.session.get(SamplingPoint, int(point_id))
    except (TypeError, ValueError):
        return None
    if point is None or (plot is not None and point.plot_id != plot.id):
        return None
    owned, err = get_owned_plot(point.plot_id)
    return None if err else point


# ----------------------------------------------------------------------------
# Device keys (the plain key is shown once; only its SHA-256 hash is stored)
# ----------------------------------------------------------------------------

def hash_device_key(key):
    import hashlib
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def generate_device_key():
    """Returns (plain_key, sha256_hash, prefix)."""
    key = 'agl_' + secrets.token_urlsafe(24)
    return key, hash_device_key(key), key[:8]


# ----------------------------------------------------------------------------
# CSRF (session token, header X-CSRFToken)
# ----------------------------------------------------------------------------

CSRF_HEADER = 'X-CSRFToken'
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


def ensure_csrf_token():
    token = session.get('csrf_token')
    if not token:
        token = secrets.token_hex(32)
        session['csrf_token'] = token
    return token


def csrf_ok():
    sent = request.headers.get(CSRF_HEADER) or request.headers.get('X-CSRF-Token') or ''
    expected = session.get('csrf_token') or ''
    return bool(expected) and bool(sent) and hmac.compare_digest(sent, expected)


def csrf_guard():
    """Return an error response for a mutating request without a valid token."""
    if request.method in SAFE_METHODS:
        return None
    if not csrf_ok():
        return json_error(400, 'csrf_failed',
                          'Security token missing or invalid. Refresh the page and try again.')
    return None


# ----------------------------------------------------------------------------
# Rate limiting (in-memory, per process; use Redis/Flask-Limiter for multi-host)
# ----------------------------------------------------------------------------

class RateLimiter:
    def __init__(self):
        self._hits = {}
        self._last_prune = 0.0

    def _prune(self, now):
        if now - self._last_prune < 60:
            return
        self._last_prune = now
        for key in [k for k, (ts, win) in self._hits.items() if not ts or now - ts[-1] > win]:
            self._hits.pop(key, None)

    def hit(self, key, limit, window):
        """Record an attempt. Returns (allowed, retry_after_seconds)."""
        now = time.time()
        self._prune(now)
        stamps, _ = self._hits.get(key, ([], window))
        stamps = [t for t in stamps if now - t < window]
        if len(stamps) >= limit:
            self._hits[key] = (stamps, window)
            return False, max(1, int(window - (now - stamps[0])))
        stamps.append(now)
        self._hits[key] = (stamps, window)
        return True, 0

    def reset(self, key):
        self._hits.pop(key, None)

    def clear(self):
        self._hits.clear()


limiter = RateLimiter()


def client_ip():
    return request.remote_addr or 'unknown'


def too_many(retry_after):
    resp = jsonify({'success': False, 'error': 'rate_limited',
                    'message': 'Too many attempts. Please wait a few minutes and try again.'})
    resp.status_code = 429
    resp.headers['Retry-After'] = str(retry_after)
    return resp


# ----------------------------------------------------------------------------
# Security headers
# ----------------------------------------------------------------------------

def build_csp(google_enabled=False):
    script = ["'self'"]
    style = ["'self'", "'unsafe-inline'", 'https://fonts.googleapis.com']
    connect = ["'self'"]
    frame = ["'none'"]
    if google_enabled:
        script.append('https://accounts.google.com/gsi/client')
        style.append('https://accounts.google.com/gsi/style')
        connect.append('https://accounts.google.com/gsi/')
        frame = ['https://accounts.google.com/gsi/']
    return '; '.join([
        "default-src 'self'",
        'script-src ' + ' '.join(script),
        'style-src ' + ' '.join(style),
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data: blob: https://*.tile.openstreetmap.org https://server.arcgisonline.com",
        'connect-src ' + ' '.join(connect),
        'frame-src ' + ' '.join(frame),
        "worker-src 'self'",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def init_security_headers(app):
    @app.after_request
    def _headers(resp):
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'DENY')
        resp.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        resp.headers.setdefault('Permissions-Policy', 'camera=(self), geolocation=(self), microphone=(self)')
        if resp.mimetype == 'text/html':
            resp.headers.setdefault('Content-Security-Policy',
                                    build_csp(bool(app.config.get('GOOGLE_CLIENT_ID'))))
        if request.path.startswith('/api/'):
            resp.headers['Cache-Control'] = 'no-store'
        if app.config.get('SESSION_COOKIE_SECURE'):
            resp.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        return resp


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------

EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$')
PHONE_RE = re.compile(r'^[0-9+()\-\s.]{5,30}$')

TEXTURES = {
    'loam': 'loam', 'sandy loam': 'sandy loam', 'clay loam': 'clay loam',
    'clay': 'clay', 'sandy': 'sandy', 'silt': 'silt', 'silty loam': 'silty loam',
}
DRAINAGE = {'well drained': 'Well Drained', 'moderate': 'Moderate', 'poorly drained': 'Poorly Drained'}
MODES = {'direct probe': 'Direct Probe', 'prepared solution': 'Prepared Solution',
         'manual': 'Manual', 'lab analysis': 'Lab Analysis'}
CONNECTIONS = {'bluetooth': 'Bluetooth', 'usb': 'USB', 'wi-fi': 'Wi-Fi', 'wifi': 'Wi-Fi', 'manual': 'Manual'}
CURRENCIES = {'UGX', 'KES', 'TZS', 'RWF', 'USD', 'EUR', 'GBP'}

SOIL_RANGES = {
    'ph': (3.0, 11.0),
    'nitrogen': (0, 500),
    'phosphorus': (0, 500),
    'potassium': (0, 2000),
    'moisture': (0, 100),
    'ec_ds_m': (0, 20),
    'temperature_c': (-5, 55),
    'organic_matter': (0, 40),
    'organic_carbon': (0, 25),
    'soil_depth_cm': (0, 500),
}


def clean_text(value, max_len, default=''):
    if value is None:
        return default
    text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', str(value)).strip()
    return text[:max_len] if text else default


def clean_email(value):
    email = clean_text(value, 180).lower()
    return email if EMAIL_RE.match(email) else None


def clean_phone(value):
    phone = clean_text(value, 30)
    if not phone:
        return None
    return phone if PHONE_RE.match(phone) else False


def parse_float(value, name, lo=None, hi=None):
    """Return (float|None, error|None). Empty -> None. NaN/inf/out-of-range -> error."""
    if value is None or value == '':
        return None, None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None, f'Invalid number for {name}.'
    if math.isnan(num) or math.isinf(num):
        return None, f'Invalid number for {name}.'
    if lo is not None and (num < lo or num > hi):
        return None, f'{name} must be between {lo} and {hi}.'
    return num, None


def validate_soil_payload(data):
    """Return (True, cleaned) or (False, message)."""
    data = data or {}
    if not isinstance(data, dict):
        return False, 'Invalid request.'
    cleaned = {}
    for key, (lo, hi) in SOIL_RANGES.items():
        val, err = parse_float(data.get(key), key, lo, hi)
        if err:
            return False, err
        cleaned[key] = val

    tex = clean_text(data.get('texture'), 50).lower()
    if tex and tex not in TEXTURES:
        return False, 'Unknown soil texture.'
    cleaned['texture'] = TEXTURES.get(tex)

    drn = clean_text(data.get('drainage'), 50).lower().replace('-', ' ')
    if drn and drn not in DRAINAGE:
        return False, 'Unknown drainage class.'
    cleaned['drainage'] = DRAINAGE.get(drn)

    mode = clean_text(data.get('measurement_mode'), 40, 'Manual').lower()
    if mode not in MODES:
        return False, 'Unknown measurement mode.'
    cleaned['measurement_mode'] = MODES[mode]

    conn = clean_text(data.get('connection_source') or data.get('source_type'), 20, 'Manual').lower()
    if conn not in CONNECTIONS:
        return False, 'Unknown connection type.'
    cleaned['connection_source'] = CONNECTIONS[conn]

    cleaned['device_id'] = clean_text(data.get('device_id'), 50).upper() or None

    for key, lo, hi in (('gps_lat', -90, 90), ('gps_lng', -180, 180), ('gps_accuracy_m', 0, 100000)):
        val, err = parse_float(data.get(key), key, lo, hi)
        cleaned[key] = None if err else val
    return True, cleaned


def missing_soil_inputs(soil):
    """Names of required inputs absent from a soil reading (empty list = enough data)."""
    if soil is None:
        return ['soil reading']
    missing = []
    if soil.ph is None:
        missing.append('pH')
    if soil.moisture is None:
        missing.append('moisture')
    if not soil.texture:
        missing.append('texture')
    npk = [soil.nitrogen, soil.phosphorus, soil.potassium]
    if sum(v is not None for v in npk) < 2:
        missing.append('at least two of N, P, K')
    return missing


def validate_geojson_polygon(geom, max_points=500):
    """Return (True, normalised_geometry) or (False, message). Rings are closed and coerced to floats."""
    if not geom or not isinstance(geom, dict):
        return False, 'geometry must be a GeoJSON object'
    if geom.get('type') != 'Polygon':
        return False, 'geometry must be a Polygon'
    coords = geom.get('coordinates')
    if not isinstance(coords, list) or not coords or not isinstance(coords[0], list):
        return False, 'invalid polygon coordinates'
    ring = coords[0]
    if len(ring) > max_points:
        return False, f'polygon too large (max {max_points} points)'
    pts = []
    for pt in ring:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            return False, 'invalid coordinate pair'
        try:
            lng, lat = float(pt[0]), float(pt[1])
        except (TypeError, ValueError):
            return False, 'coordinates must be numbers'
        if math.isnan(lng) or math.isnan(lat) or not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return False, 'coordinates out of world bounds'
        pts.append([lng, lat])
    if pts and pts[0] != pts[-1]:
        pts.append(list(pts[0]))
    distinct = {tuple(p) for p in pts}
    if len(pts) < 4 or len(distinct) < 3:
        return False, 'polygon needs at least 3 distinct corners'
    return True, {'type': 'Polygon', 'coordinates': [pts]}


def validate_crop(value, allowed):
    crop = clean_text(value, 80, 'Maize')
    return crop if crop in allowed else None


def validate_currency(value):
    cur = clean_text(value, 10, 'UGX').upper()
    return cur if cur in CURRENCIES else None
