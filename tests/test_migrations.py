import sqlalchemy as sa
from flask_migrate import upgrade

from app import create_app
from config import Config


def _app(tmp_path):
    class Cfg(Config):
        TESTING = True
        AUTO_MIGRATE = False
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'm.db')
        SECRET_KEY = 'x' * 40
    return create_app(Cfg)


def test_fresh_database_gets_full_schema(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        upgrade()
        from app import db
        names = set(sa.inspect(db.engine).get_table_names())
        assert {'users', 'plots', 'soil_readings', 'assessments', 'devices', 'parcel_photos',
                'regional_checks', 'ai_recommendations', 'alembic_version'} <= names
        assert 'user_id' in {c['name'] for c in sa.inspect(db.engine).get_columns('plots')}


def test_legacy_database_is_upgraded_and_demo_rows_removed(tmp_path):
    app = _app(tmp_path)
    with app.app_context():
        from app import db
        with db.engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, "
                                 "email VARCHAR(180) NOT NULL, password_hash VARCHAR(256) NOT NULL, created_at DATETIME)"))
            conn.execute(sa.text("CREATE TABLE plots (id INTEGER PRIMARY KEY, name VARCHAR(150) NOT NULL, area_ha FLOAT)"))
            conn.execute(sa.text("CREATE TABLE soil_readings (id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL, ph FLOAT, "
                                 "is_simulated BOOLEAN DEFAULT 0)"))
            conn.execute(sa.text("INSERT INTO plots (id, name, area_ha) VALUES (1, 'Old farm', 1.0)"))
            conn.execute(sa.text("INSERT INTO soil_readings (plot_id, ph, is_simulated) VALUES (1, 6.1, 0), (1, 5.5, 1)"))
        upgrade()
        insp = sa.inspect(db.engine)
        assert 'user_id' in {c['name'] for c in insp.get_columns('plots')}
        assert 'session_version' in {c['name'] for c in insp.get_columns('users')}
        soil_cols = {c['name'] for c in insp.get_columns('soil_readings')}
        assert 'is_simulated' not in soil_cols and 'device_id' in soil_cols
        with db.engine.connect() as conn:
            rows = conn.execute(sa.text("SELECT ph FROM soil_readings")).fetchall()
        assert [r[0] for r in rows] == [6.1]       # simulated reading deleted, real one kept


def test_passwords_are_dropped_and_default_admins_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv('ADMIN_EMAIL', 'boss@example.com')
    app = _app(tmp_path)
    with app.app_context():
        from app import db
        with db.engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, "
                                 "email VARCHAR(180) NOT NULL, password_hash VARCHAR(256) NOT NULL, "
                                 "role VARCHAR(20), status VARCHAR(20), created_at DATETIME)"))
            conn.execute(sa.text("CREATE UNIQUE INDEX ix_users_email ON users (email)"))
            conn.execute(sa.text("INSERT INTO users (name, email, password_hash, role, status) VALUES "
                                 "('Default', 'admin@agriland.app', 'x', 'admin', 'Active'), "
                                 "('Boss', 'boss@example.com', 'x', 'admin', 'Active'), "
                                 "('Farmer', 'farmer@example.com', 'x', 'user', 'Active')"))
        upgrade()
        insp = sa.inspect(db.engine)
        cols = {c['name'] for c in insp.get_columns('users')}
        assert 'password_hash' not in cols and 'google_sub' in cols
        with db.engine.connect() as conn:
            rows = dict(conn.execute(sa.text("SELECT email, status FROM users")).fetchall())
        assert rows == {'admin@agriland.app': 'Disabled', 'boss@example.com': 'Active', 'farmer@example.com': 'Active'}
        assert any(i['unique'] for i in insp.get_indexes('users') if i['column_names'] == ['email'])   # index survived
