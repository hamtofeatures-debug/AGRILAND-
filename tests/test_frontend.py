"""Static checks that catch the kind of mistake a template edit can make."""
import glob
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..')
# One screen per step, in the Master Package order:
# map -> sampling plan -> soil (SoilScan reading / details by hand) -> suitability -> enterprise
# -> investment -> passport
SECTIONS = ['view-home', 'view-parcel', 'view-scanner', 'view-map', 'view-sampling', 'view-soil',
            'view-details', 'view-assess', 'view-enterprise', 'view-investment', 'view-passport',
            'view-reports', 'view-profile', 'view-settings', 'view-setlanguage', 'view-setnotify',
            'view-setlocation', 'view-setsoilscan', 'view-setprivacy', 'view-setabout', 'view-admin']
# ids created at run time, or only used behind a null check for optional elements
DYNAMIC_IDS = {'offline-banner', 'nav-admin'}


def page(app):
    return app.test_client().get('/').get_data(as_text=True)


def test_every_screen_is_on_the_page(app):
    html = page(app)
    found = re.findall(r'<section id="([a-z-]+)"', html)
    assert found == SECTIONS
    assert 'id="map"' in html
    assert len(re.findall(r'<div\b', html)) == len(re.findall(r'</div>', html))


def test_every_element_the_scripts_look_up_exists(app):
    ids = set(re.findall(r'id="([^"]+)"', page(app)))
    missing = {}
    for path in glob.glob(os.path.join(ROOT, 'app', 'static', 'js', '*.js')):
        name = os.path.basename(path)
        if name == 'soilscan_link.js':
            continue
        src = open(path, encoding='utf-8').read()
        for found in re.findall(r"(?:\bel|\$|getElementById)\(\s*['\"]([A-Za-z0-9_-]+)['\"]\s*\)", src):
            if found not in ids and found not in DYNAMIC_IDS:
                missing.setdefault(found, set()).add(name)
    assert not missing, missing


def test_no_script_still_calls_removed_endpoints():
    banned = ('/api/auth/login', '/api/auth/register', '/api/auth/change-password', 'reset-password',
              '/api/soilscan/simulate', "'/api/calibration'")
    for path in glob.glob(os.path.join(ROOT, 'app', 'static', 'js', '*.js')):
        src = open(path, encoding='utf-8').read()
        for word in banned:
            assert word not in src, (os.path.basename(path), word)


def test_all_script_tags_point_at_real_files(app):
    html = page(app)
    for src in re.findall(r'<script src="([^"]+)"', html):
        path = src.split('?')[0]
        assert app.test_client().get(path).status_code == 200, path
    for href in re.findall(r'<link[^>]+href="(/static/[^"]+)"', html):
        assert app.test_client().get(href.split('?')[0]).status_code == 200, href


def test_home_steps_follow_the_master_order(app):
    html = page(app)
    steps = re.findall(r'data-step="([a-z]+)"', html)
    assert steps == ['map', 'sampling', 'soil', 'assess', 'enterprise', 'investment', 'passport']


def test_saving_a_parcel_opens_the_sampling_plan():
    root = os.path.join(ROOT, 'app', 'static', 'js')
    map_js = open(os.path.join(root, 'map.js'), encoding='utf-8').read()
    flow_js = open(os.path.join(root, 'flow.js'), encoding='utf-8').read()
    # map.js hands over to the flow right after the save succeeded ...
    assert 'AgrilandFlow.afterSave(data.plot_id' in map_js
    # ... and the flow opens the sampling plan, which offers SoilScan readings and soil details by hand
    after = flow_js[flow_js.index('afterSave: function'):]
    assert "showView('sampling')" in after.split('describePoint')[0]


def test_every_tile_and_button_points_at_a_real_screen(app):
    html = page(app)
    screens = {n[len('view-'):] for n in SECTIONS}
    targets = set(re.findall(r'data-view="([a-z]+)"', html))
    assert targets <= screens, targets - screens


def test_settings_gear_is_in_the_top_bar_and_has_the_six_rows(app):
    html = page(app)
    bar = html[html.index('<header class="app-bar">'):html.index('</header>')]
    assert 'data-view="settings"' in bar and 'fa-gear' in bar
    assert 'crosshairs' not in bar and bar.count('icon-btn') == 1          # only the gear, like the mockup
    block = html[html.index('id="view-settings"'):html.index('id="view-setlanguage"')]
    rows = re.findall(r'<b>([^<]+)</b>', block)
    assert rows == ['Theme', 'Language', 'Notifications', 'Location', 'SoilScan', 'Privacy', 'About AGRILAND']
    assert 'Smart Farming. Better Tomorrow.' in block and 'Version 1.0.0' in block


def test_theme_is_applied_before_the_page_paints(app):
    html = page(app)
    head = html[:html.index('</head>')]
    assert 'js/theme.js' in head
    js = open(os.path.join(ROOT, 'app', 'static', 'js', 'theme.js'), encoding='utf-8').read()
    assert 'data-bs-theme' in js and 'agriland.theme' in js


def test_soilscan_screens_use_the_package_wording(app):
    html = page(app)
    ss = html[html.index('id="view-setsoilscan"'):html.index('id="view-setprivacy"')]
    for text in ('Connect by Bluetooth', 'Connect by USB', 'How to connect', 'Register &amp; get device key',
                 'Printed on the back of your SoilScan Mini.', 'Copy this now and put it in your device',
                 'It is shown only once.', 'Server address for the device', 'Nordic UART Service (NUS)',
                 'App (Chrome/Edge) talks to the board over the USB cable',
                 'GPS is not read by the device', 'const char* DEVICE_KEY    = "agl_PASTE_YOUR_KEY_HERE";',
                 '#define ENABLE_WIFI_SYNC 1', 'This page is not secure (HTTPS).',
                 'Save automatically after &ldquo;Read all&rdquo;'):
        assert text in ss, text
    soil = html[html.index('id="view-soil"'):html.index('id="view-details"')]
    for text in ('Device Connected', 'Read all four', 'GPS Point', 'Save Reading',
                 'Connect a SoilScan to check its calibration', 'Using a Wi-Fi SoilScan instead?',
                 'Enter or edit values by hand',
                 'The system verifies each reading automatically: calibrated SoilScan, plausible values and taken at the planned point.'):
        assert text in soil, text


def test_spora_waiting_indicator_is_the_connecting_globe():
    js = open(os.path.join(ROOT, 'app', 'static', 'js', 'spora.js'), encoding='utf-8').read()
    css = open(os.path.join(ROOT, 'app', 'static', 'css', 'spora-overlay.css'), encoding='utf-8').read()
    assert 'makeGlobe()' in js and 'Spora is thinking…' not in js          # no more text bubble
    assert '@keyframes spora-form' in css and '@keyframes spora-join' in css       # dots line -> globe -> line, links join up
    assert 'prefers-reduced-motion' in css                                 # calm version for people who ask for less motion


def test_service_worker_precache_files_exist():
    """Every URL the service worker precaches must exist (a typo here silently breaks offline start)."""
    import os
    import re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, 'app', 'static', 'sw.js'), encoding='utf-8').read()
    block = src[src.index('const SHELL_URLS'):src.index('];', src.index('const SHELL_URLS'))]
    urls = re.findall(r"'(/[^']*)'", block)
    assert len(urls) > 10
    missing = [u for u in urls if u.startswith('/static/') and not os.path.isfile(os.path.join(root, 'app', u.lstrip('/')))]
    assert not missing, missing


def test_favicon_does_not_404(app):
    client = app.test_client()
    r = client.get('/favicon.ico')
    assert r.status_code == 302 and r.headers['Location'].endswith('/static/img/logo.svg')


def test_passport_qr_is_accessible_and_targets_the_app(app):
    html = page(app)
    assert 'aria-labelledby="passport-title"' in html
    assert '<dl class="pp-rows">' in html
    assert 'id="pp-app-link"' in html
    assert 'aria-live="polite"' in html
    flow_js = open(os.path.join(ROOT, 'app', 'static', 'js', 'flow.js'), encoding='utf-8').read()
    assert "img.alt = 'QR code to open the AGRILAND app'" in flow_js
    assert 'drawQr(appUrl)' in flow_js
    assert 'var url = link && link.href ? link.href' in flow_js


def test_desktop_admin_layout_and_navigation_are_present(app):
    html = page(app)
    assert 'app-main' in html and 'desk-nav' in html
    assert 'admin-stat-grid' in html and 'admin-dashboard-grid' in html
    assert 'data-admin-link' in html
    css = open(os.path.join(ROOT, 'app', 'static', 'css', 'agriland.css'), encoding='utf-8').read()
    assert '@media (min-width: 992px)' in css
    assert 'grid-template-columns: repeat(6' in css
    admin_js = open(os.path.join(ROOT, 'app', 'static', 'js', 'admin.js'), encoding='utf-8').read()
    assert 'tableShell' in admin_js and 'admin-table' in admin_js
    assert "querySelectorAll('[data-admin-link]')" in admin_js
