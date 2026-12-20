import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app, db  # noqa: E402
from app.security import limiter  # noqa: E402
from config import Config  # noqa: E402


CLIENT_ID = 'test-client.apps.googleusercontent.com'


@pytest.fixture(autouse=True)
def fake_google(monkeypatch):
    """Stand-in for Google's signature check: the 'token' is just JSON claims.
    The real verifier (signature, exp, aud, iss) belongs to google-auth; everything the app does
    with the claims (nonce, verified email, account linking, admin promotion) runs for real."""
    from app.services import google_auth

    def verify(token, client_id):
        try:
            claims = json.loads(token)
        except ValueError:
            raise ValueError('bad token')
        if claims.get('aud') != client_id:
            raise ValueError('wrong audience')
        if claims.get('forged'):
            raise ValueError('bad signature')
        return claims

    monkeypatch.setattr(google_auth, 'verify_google_credential', verify)


@pytest.fixture(autouse=True)
def offline_climate(monkeypatch):
    """Tests never touch the network: by default the climate service is 'unreachable'.
    Tests that need data patch app.services.climate.fetch_power_climatology themselves."""
    from app.services import climate

    def unreachable(lat, lng, http=None):
        raise climate.ClimateUnavailable('The climate service could not be reached right now.')

    monkeypatch.setattr(climate, 'fetch_power_climatology', unreachable)


@pytest.fixture()
def app(tmp_path):
    class TestConfig(Config):
        TESTING = True
        AUTO_MIGRATE = False
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'test.db')
        SECRET_KEY = 'test-secret-key-test-secret-key-0000'
        SESSION_COOKIE_SECURE = False
        GOOGLE_CLIENT_ID = 'test-client.apps.googleusercontent.com'
        ADMIN_EMAILS = frozenset({'admin@test.local'})
        SPORA_UPLOAD_DIR = str(tmp_path / 'spora_uploads')
        PARCEL_PHOTO_UPLOAD_DIR = str(tmp_path / 'parcel_photos')
        GEMINI_API_KEY = ''          # tests never call a real AI provider
        GROQ_API_KEY = ''
        GROQ_MODEL = ''
        MISTRAL_API_KEY = ''
        MISTRAL_MODEL = 'mistral-test'

    application = create_app(TestConfig)
    limiter.clear()
    # No app context stays open during the test: a long-lived context would share flask.g
    # (and so the logged-in user) between requests made by different test clients.
    with application.app_context():
        db.create_all()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


class Client:
    """Test client that handles the CSRF token like the browser code does."""

    def __init__(self, app):
        self.c = app.test_client()

    def token(self):
        return self.c.get('/api/auth/csrf').get_json()['csrf_token']

    def get(self, url):
        return self.c.get(url)

    def post(self, url, json=None, csrf=True, method='post'):
        headers = {'X-CSRFToken': self.token()} if csrf else {}
        return getattr(self.c, method)(url, json=json if json is not None else {}, headers=headers)

    def google_login(self, email, name=None, sub=None, nonce='auto', **claims):
        """Sign in the way the browser does: fetch a nonce, 'get' a token from Google, post it."""
        if nonce == 'auto':
            nonce = self.c.get('/api/auth/google/nonce').get_json()['nonce']
        body = {'sub': sub or 'sub-' + email, 'email': email, 'email_verified': True,
                'name': name or email.split('@')[0].title(), 'aud': CLIENT_ID, 'nonce': nonce}
        body.update(claims)
        return self.c.post('/api/auth/google', json={'credential': json.dumps(body)})


@pytest.fixture()
def make_client(app):
    return lambda: Client(app)


@pytest.fixture()
def alice(make_client):
    c = make_client()
    assert c.google_login('alice@test.local', 'Alice').status_code == 200
    return c


@pytest.fixture()
def bob(make_client):
    c = make_client()
    assert c.google_login('bob@test.local', 'Bob').status_code == 200
    return c


@pytest.fixture()
def admin(make_client):
    c = make_client()
    assert c.google_login('admin@test.local', 'Admin').status_code == 200
    return c


SQUARE = {'type': 'Polygon', 'coordinates': [[[32.0, 2.0], [32.0009, 2.0], [32.0009, 2.0009], [32.0, 2.0009], [32.0, 2.0]]]}

GOOD_SOIL = {'ph': 6.2, 'nitrogen': 28, 'phosphorus': 22, 'potassium': 110, 'moisture': 24,
             'texture': 'loam', 'drainage': 'Well Drained', 'measurement_mode': 'Manual'}


def make_plot(client, name='Farm'):
    r = client.post('/api/plots', {'name': name, 'geometry': SQUARE})
    assert r.status_code == 200, r.get_json()
    return r.get_json()['plot_id']
