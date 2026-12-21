import hashlib
import os

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, send_file, url_for
from flask_login import current_user

main_bp = Blueprint('main', __name__)

_ASSET_CACHE = {}


def asset_version(filename):
    """Content hash for cache-busting static URLs (computed once per file per process)."""
    path = os.path.join(current_app.static_folder, filename)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return '0'
    cached = _ASSET_CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    with open(path, 'rb') as fh:
        digest = hashlib.md5(fh.read()).hexdigest()[:10]
    _ASSET_CACHE[path] = (mtime, digest)
    return digest


def build_version():
    """One token that changes whenever any shell asset changes (used by the service worker)."""
    names = ['css/agriland.css', 'css/spora-overlay.css', 'css/settings.css', 'css/style.css', 'js/theme.js', 'js/settings.js', 'js/soilscan.js', 'js/boot.js', 'js/safe-dom.js',
             'js/auth-gate.js', 'js/map.js', 'js/spora.js', 'js/nav.js', 'js/admin.js', 'js/extras.js', 'js/flow.js',
             'js/offline.js', 'js/devices.js', 'js/soilscan_link.js', 'js/calibration-admin.js', 'manifest.json',
             'vendor/chartjs/chart.umd.min.js']
    joined = ''.join(asset_version(n) for n in names) + asset_version('sw.js')
    return hashlib.md5(joined.encode()).hexdigest()[:10]


@main_bp.app_context_processor
def _inject():
    from flask import url_for

    def static_v(filename):
        return url_for('static', filename=filename, v=asset_version(filename))
    return {'static_v': static_v}


@main_bp.route('/')
def index():
    cfg = current_app.config
    resp = Response(render_template(
        'index.html',
        default_lat=cfg['DEFAULT_LAT'], default_lng=cfg['DEFAULT_LNG'],
        default_zoom=cfg['DEFAULT_ZOOM'], region_name=cfg['DEFAULT_REGION_NAME'],
        app_name=cfg['APP_NAME'], app_tagline=cfg['APP_TAGLINE'], app_version=cfg['APP_VERSION'],
    ), mimetype='text/html')
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


@main_bp.route('/sw.js')
def service_worker():
    path = os.path.join(current_app.static_folder, 'sw.js')
    with open(path, encoding='utf-8') as fh:
        body = fh.read().replace('__BUILD__', build_version())
    resp = Response(body, mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp


@main_bp.route('/favicon.ico')
def favicon():
    return redirect(url_for('static', filename='img/logo.svg'), code=302)


@main_bp.route('/healthz')
def healthz():
    """Liveness probe for Docker / load balancers (no data, no auth)."""
    return {'status': 'ok'}


@main_bp.route('/media/spora/<int:att_id>')
def spora_media_file(att_id):
    """A photo or video attached in SPORA: only its owner can open it. Range requests work, so videos seek."""
    from app.models.chat import SporaAttachment
    from app.services import spora_media
    if not current_user.is_authenticated:
        return jsonify({'success': False, 'error': 'login_required', 'message': 'Please log in.'}), 401
    att = SporaAttachment.query.filter_by(id=att_id, user_id=current_user.id).first_or_404()
    try:
        resp = send_file(spora_media.path_for(att), mimetype=att.mime, conditional=True, max_age=0)
    except FileNotFoundError:
        return ('Not found', 404)
    resp.headers['Cache-Control'] = 'private, max-age=3600'
    resp.headers['Content-Disposition'] = 'inline'
    return resp
