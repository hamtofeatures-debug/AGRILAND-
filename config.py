import os
import secrets

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, 'instance')


def _truthy(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _load_secret_key():
    """
    SECRET_KEY from the environment, otherwise a random key persisted in
    instance/.secret_key so every gunicorn worker (and every restart) shares it.
    There is no hardcoded fallback.
    """
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key, False
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    path = os.path.join(INSTANCE_DIR, '.secret_key')
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            key = fh.read().strip()
        if len(key) >= 32:
            return key, True
    except FileNotFoundError:
        pass
    key = secrets.token_hex(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        fh.write(key)
    return key, True


_SECRET, _SECRET_FROM_FILE = _load_secret_key()
_ENV = os.environ.get('FLASK_ENV', os.environ.get('ENV', 'development')).lower()


class Config:
    ENV = _ENV
    IS_PRODUCTION = _ENV == 'production'

    SECRET_KEY = _SECRET
    SECRET_KEY_FROM_FILE = _SECRET_FROM_FILE

    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(INSTANCE_DIR, 'agriland.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    DEFAULT_LAT = float(os.environ.get('DEFAULT_LAT', 2.7746))
    DEFAULT_LNG = float(os.environ.get('DEFAULT_LNG', 32.2990))
    DEFAULT_ZOOM = int(os.environ.get('DEFAULT_ZOOM', 12))
    DEFAULT_REGION_NAME = os.environ.get('DEFAULT_REGION_NAME', 'Gulu District, Uganda')

    APP_NAME = 'AGRILAND'
    APP_TAGLINE = 'Agricultural Land Mapping & Investment Decision Support'

    # Sign-in is Google-only. A Google account whose verified email is listed here becomes an admin
    # when it signs in (ADMIN_EMAIL, and/or a comma-separated ADMIN_EMAILS).
    GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '').strip()
    ADMIN_EMAILS = frozenset(
        e.strip().lower()
        for e in (os.environ.get('ADMIN_EMAIL', '') + ',' + os.environ.get('ADMIN_EMAILS', '')).split(',')
        if e.strip())

    # Climate for a parcel is fetched from its location (NASA POWER long-term averages, no key needed)
    CLIMATE_AUTOFILL = _truthy('CLIMATE_AUTOFILL', default=True)
    CLIMATE_RETRY_HOURS = int(os.environ.get('CLIMATE_RETRY_HOURS', 6))   # wait before asking again after a failure

    # SoilScan devices
    REQUIRE_CALIBRATION = _truthy('REQUIRE_CALIBRATION', default=True)   # device uploads need a valid certificate
    ARM_TTL_MINUTES = int(os.environ.get('ARM_TTL_MINUTES', 15))         # how long "Connect device" stays armed
    DEVICE_RATE_LIMIT = int(os.environ.get('DEVICE_RATE_LIMIT', 60))     # uploads per minute per device

    # Cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = _truthy('SESSION_COOKIE_SECURE', default=(_ENV == 'production'))
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = 'Lax'
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    REMEMBER_COOKIE_DURATION = 60 * 60 * 24 * 14

    # Limits
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024      # 1 MB request bodies
    MAX_PLOTS_PER_USER = int(os.environ.get('MAX_PLOTS_PER_USER', 200))
    MAX_POLYGON_POINTS = int(os.environ.get('MAX_POLYGON_POINTS', 500))
    LOGIN_LIMIT = int(os.environ.get('LOGIN_LIMIT', 20))          # Google sign-in attempts ...
    LOGIN_WINDOW = int(os.environ.get('LOGIN_WINDOW', 900))       # ... per 15 minutes per IP
    SPORA_LIMIT = int(os.environ.get('SPORA_LIMIT', 30))          # messages per minute per user
    TRUST_PROXY = _truthy('TRUST_PROXY')                          # set behind nginx/Render/Heroku

    # Run Alembic migrations automatically at start-up
    AUTO_MIGRATE = _truthy('AUTO_MIGRATE', default=True)

