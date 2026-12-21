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
    APP_VERSION = os.environ.get('APP_VERSION', '1.0.0')
    APP_TAGLINE = 'Agricultural Land Mapping & Investment Decision Support'
    APP_BASE_URL = os.environ.get('APP_BASE_URL', '').strip()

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
    SESSION_COOKIE_SECURE = _truthy('SESSION_COOKIE_SECURE', default=False)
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
    # A reading relayed by the phone from a calibrated, registered SoilScan over Bluetooth/USB can be 'Verified'
    # (the Master Package rule). Set SOILSCAN_RELAY_VERIFY=off for the strict rule: only the device's own
    # authenticated upload (Wi-Fi + device key) can ever be Verified.
    SOILSCAN_RELAY_VERIFY = os.environ.get('SOILSCAN_RELAY_VERIFY', 'on').lower() != 'off'

    # SPORA's AI brain (keys stay on the server). With no key set SPORA uses its built-in knowledge only.
    SPORA_AI_ENABLED = os.environ.get('SPORA_AI_ENABLED', 'true').lower() != 'false'
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')
    GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash')
    GROQ_API_KEY = os.environ.get('GROQ_API_KEY', '')
    GROQ_MODEL = os.environ.get('GROQ_MODEL', '')
    MISTRAL_API_KEY = os.environ.get('MISTRAL_API_KEY', '').strip()
    MISTRAL_MODEL = os.environ.get('MISTRAL_MODEL', 'mistral-small-latest').strip()
    SPORA_FALLBACK_ENABLED = os.environ.get('SPORA_FALLBACK_ENABLED', 'true').lower() != 'false'
    SPORA_AI_TIMEOUT = float(os.environ.get('SPORA_AI_TIMEOUT', 20))                 # seconds per provider call
    SPORA_AI_MAX_TOKENS = int(os.environ.get('SPORA_AI_MAX_TOKENS', 900))
    SPORA_AI_PER_MINUTE = int(os.environ.get('SPORA_AI_PER_MINUTE', 10))             # AI answers per user per minute
    SPORA_AI_DAILY_LIMIT = int(os.environ.get('SPORA_AI_DAILY_LIMIT', 100))          # AI answers per user per day

    REGIONAL_CHECK_TIMEOUT = float(os.environ.get('REGIONAL_CHECK_TIMEOUT', 10))
    REGIONAL_CHECK_PER_MINUTE = int(os.environ.get('REGIONAL_CHECK_PER_MINUTE', 10))
    RECOMMENDATION_AI_PER_MINUTE = int(os.environ.get('RECOMMENDATION_AI_PER_MINUTE', 5))
    RECOMMENDATION_AI_DAILY_LIMIT = int(os.environ.get('RECOMMENDATION_AI_DAILY_LIMIT', 20))

    # Photos and videos farmers attach in SPORA (stored on disk, served only to their owner)
    SPORA_UPLOAD_DIR = os.environ.get('SPORA_UPLOAD_DIR') or os.path.join(INSTANCE_DIR, 'spora_uploads')
    SPORA_MAX_IMAGE_BYTES = int(os.environ.get('SPORA_MAX_IMAGE_MB', 10)) * 1024 * 1024
    SPORA_MAX_VIDEO_BYTES = int(os.environ.get('SPORA_MAX_VIDEO_MB', 25)) * 1024 * 1024
    SPORA_MAX_ATTACHMENTS = 4                                      # per message
    SPORA_MAX_STORED_ATTACHMENTS = int(os.environ.get('SPORA_MAX_STORED_ATTACHMENTS', 200))   # per user

    PARCEL_PHOTO_UPLOAD_DIR = os.environ.get('PARCEL_PHOTO_UPLOAD_DIR') or os.path.join(INSTANCE_DIR, 'parcel_photos')
    PARCEL_PHOTO_MAX_BYTES = int(os.environ.get('PARCEL_PHOTO_MAX_MB', 8)) * 1024 * 1024
    TRUST_PROXY = _truthy('TRUST_PROXY')                          # set behind nginx/Render/Heroku

    # Run Alembic migrations automatically at start-up
    AUTO_MIGRATE = _truthy('AUTO_MIGRATE', default=True)

