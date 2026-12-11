"""Static checks that catch the kind of mistake a template edit can make."""
import glob
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..')
SECTIONS = ['view-home', 'view-scanner', 'view-map', 'view-soil', 'view-climate', 'view-assess', 'view-enterprise',
            'view-investment', 'view-reports', 'view-profile', 'view-admin']
PARCEL_SCREENS = ['view-map', 'view-soil', 'view-climate', 'view-assess', 'view-enterprise', 'view-investment',
                  'view-reports']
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


def test_home_tiles_follow_the_workflow_order(app):
    html = page(app)
    tiles = re.findall(r'<a class="tile"[^>]*data-view="([a-z]+)"', html)
    chrono = [t for t in tiles if t in ('map', 'soil', 'climate', 'assess', 'enterprise', 'investment', 'reports')]
    assert chrono == ['map', 'soil', 'climate', 'assess', 'enterprise', 'investment', 'reports']


def test_every_parcel_screen_has_the_step_bar(app):
    html = page(app)
    for view in PARCEL_SCREENS:
        block = html.split(f'<section id="{view}"')[1].split('</section>')[0]
        assert 'data-wf' in block, view
    assert 'data-wf' in html.split('id="home-stepper"')[1].split('<div class="tiles">')[0]


def test_money_lives_only_on_the_investment_screen(app):
    html = page(app)
    assess = html.split('<section id="view-assess"')[1].split('</section>')[0]
    for gone in ('res-capex', 'res-roi', 'res-revenue', 'res-payback', 'res-currency', 'currency'):
        assert gone not in assess, gone
    invest = html.split('<section id="view-investment"')[1].split('</section>')[0]
    for needed in ('inv-crop', 'btn-invest', 'inv-roi', 'inv-reco'):
        assert needed in invest
    assert 'currency' not in invest.lower().replace('benchmark', '')      # UGX only: no currency picker


def test_climate_is_its_own_screen_before_suitability(app):
    html = page(app)
    assert html.index('id="view-climate"') < html.index('id="view-assess"')
    assert 'id="climate-card"' in html.split('<section id="view-climate"')[1].split('</section>')[0]


def test_parcel_form_has_the_registration_details(app):
    html = page(app)
    for field in ('plot-name', 'owner-name', 'country', 'region', 'subregion', 'parish', 'village'):
        assert f'id="{field}"' in html, field


def test_no_list_renders_user_text_as_html():
    """Names typed by users must never be inserted with innerHTML."""
    import glob
    risky = []
    for path in glob.glob(os.path.join(ROOT, 'app', 'static', 'js', '*.js')):
        name = os.path.basename(path)
        if name in ('soilscan_link.js', 'safe-dom.js'):
            continue
        for n, line in enumerate(open(path, encoding='utf-8').read().splitlines(), 1):
            if 'innerHTML' in line and re.search(r'\.(plot_name|name|crop|owner_name|region|text|email)\b', line):
                risky.append(f'{name}:{n}')
    assert not risky, risky
