"""Screenless SoilScan mode: auto-save on scan, button-press pushes and Wi-Fi live updates.

The link session is tested for real with node when it is available; the app-side
wiring is guarded by static checks like the rest of the frontend suite.
"""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which('node')


def test_link_session_delivers_unsolicited_reading_pushes():
    if not NODE:
        import pytest
        pytest.skip('node is not available')
    out = subprocess.run([NODE, str(ROOT / 'tests' / 'js' / 'soilscan_link.test.js')],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_soilscan_js_auto_save_and_live_updates_are_wired():
    src = (ROOT / 'app' / 'static' / 'js' / 'soilscan.js').read_text(encoding='utf-8')
    assert "pget(PREF.auto, 'on')" in src                      # auto-save defaults to on
    assert "pget(PREF.auto, 'off')" not in src
    assert 's.onReading(onPushReading)' in src                 # button-press pushes are handled
    assert 'startSoilPoll' in src and 'stopSoilPoll' in src    # Wi-Fi live updates while armed
    assert 'Waiting for probe' in src
