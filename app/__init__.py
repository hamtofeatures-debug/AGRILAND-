import os

from flask import Flask, Request, jsonify, request
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

from config import Config

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
login_manager.login_view = None  # API returns 401 JSON instead of redirecting


class AgrilandRequest(Request):
    """Cap request bodies, with explicit limits for SPORA media and parcel-photo uploads."""

    @property
    def max_content_length(self):
        if self.method == 'POST' and self.path == '/api/spora/attachments':
            from flask import current_app
            cfg = current_app.config
            return max(cfg['SPORA_MAX_IMAGE_BYTES'], cfg['SPORA_MAX_VIDEO_BYTES']) + 256 * 1024
        if self.method == 'POST' and self.path.startswith('/api/plots/') and self.path.endswith('/photo'):
            from flask import current_app
            return current_app.config['PARCEL_PHOTO_MAX_BYTES'] + 256 * 1024
        from flask import current_app
        return current_app.config.get('MAX_CONTENT_LENGTH')


def create_app(config_class=Config):
    app = Flask(__name__)
    app.request_class = AgrilandRequest
    app.config.from_object(config_class)
    os.makedirs(app.instance_path, exist_ok=True)

    if app.config.get('TRUST_PROXY'):
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    migrate.init_app(app, db, directory=os.path.join(os.path.dirname(app.root_path), 'migrations'))
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        from app.models.user import User
        try:
            uid, _, version = str(user_id).partition('.')
            user = db.session.get(User, int(uid))
        except (TypeError, ValueError):
            return None
        if user is None or not user.is_active:
            return None
        if int(version or 1) != (user.session_version or 1):
            return None  # password changed / account disabled -> old sessions are dead
        return user

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'login_required',
                            'message': 'Create an account or log in to use AGRILAND.'}), 401
        from flask import redirect
        return redirect('/')

    from app.security import init_security_headers
    init_security_headers(app)
    _register_error_handlers(app)

    from app.routes.main import main_bp
    from app.routes.api import api_bp
    from app.routes.auth import auth_bp
    from app.routes.admin import admin_bp
    from app.routes.calibration import calibration_bp
    from app.routes.device_api import device_api_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix='/api')
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(calibration_bp, url_prefix='/api/admin/calibration')
    app.register_blueprint(device_api_bp, url_prefix='/api/v1/soilscan')

    from app import models  # noqa: F401  (register tables with SQLAlchemy / Alembic)

    if not app.config.get('TESTING'):
        if not app.config.get('GOOGLE_CLIENT_ID'):
            msg = ('GOOGLE_CLIENT_ID is not set. Sign-in is Google-only, so nobody can log in until it is configured.')
            if app.config.get('IS_PRODUCTION'):
                raise RuntimeError(msg)
            app.logger.warning(msg)
        if not app.config.get('ADMIN_EMAILS'):
            app.logger.warning('ADMIN_EMAIL is not set: no Google account will be made an administrator.')
        if app.config.get('AUTO_MIGRATE'):
            with app.app_context():
                from flask_migrate import upgrade
                upgrade()

    return app


def _register_error_handlers(app):
    def _json(status, error, message):
        return jsonify({'success': False, 'error': error, 'message': message}), status

    @app.errorhandler(400)
    def bad_request(_e):
        return _json(400, 'bad_request', 'Bad request.')

    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith('/api/'):
            return _json(404, 'not_found', 'Not found.')
        return ('Not found', 404)

    @app.errorhandler(405)
    def not_allowed(_e):
        return _json(405, 'method_not_allowed', 'Method not allowed.')

    @app.errorhandler(413)
    def too_large(_e):
        return _json(413, 'too_large', 'Request too large.')

    @app.errorhandler(500)
    def server_error(_e):
        db.session.rollback()
        return _json(500, 'server_error', 'Something went wrong on the server.')
