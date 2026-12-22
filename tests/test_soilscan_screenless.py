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


def test_field_workflow_and_reliability_are_wired():
    src = (ROOT / 'app' / 'static' / 'js' / 'soilscan.js').read_text(encoding='utf-8')
    assert "navigator.wakeLock.request('screen')" in src       # keep the screen awake mid-scan
    assert 'advanceToNextPoint' in src                         # auto-advance to the next unsampled point
    assert 'haversine' in src and 'bearingText' in src         # distance + compass guidance
    assert 'scheduleReconnect' in src                          # quiet auto-reconnect on BLE drop
    assert 'queueRequest' in src                               # offline auto-retry via offline.js
    assert 'client_recorded_at' in src                         # queued readings keep their timestamp
    assert 'brave://flags#brave-web-bluetooth-api' in src      # smarter browser hint
    link = (ROOT / 'app' / 'static' / 'js' / 'soilscan_link.js').read_text(encoding='utf-8')
    assert 'onProgress' in link                                # stability progress 1/3 -> 3/3


def test_firmware_push_reading_is_calibrated_and_deduplicated():
    src = (ROOT / 'firmware' / 'soilscan_esp32' / 'soilscan_esp32.ino').read_text(encoding='utf-8')
    push = src[src.index('void pushReading'):src.index('void pollButton')]
    # NPK values must go through the same calibration as the NPK command handler
    assert 'applyCal(calN, n)' in push and 'applyCal(calP, p)' in push and 'applyCal(calK, k)' in push
    poll = src[src.index('void pollButton'):]
    assert 'uploaded = sendReading' in poll                    # Wi-Fi result is known before pushing
    assert 'pushReading(ph, ec, moisture, uploaded)' in poll
    assert '"uploaded":true' in push.replace('\\', '')         # flag tells the phone not to save again
    app = (ROOT / 'app' / 'static' / 'js' / 'soilscan.js').read_text(encoding='utf-8')
    assert 'if (msg.uploaded)' in app                          # app shows but does not re-save


def test_uploaded_push_refreshes_map_and_next_point():
    src = (ROOT / 'app' / 'static' / 'js' / 'soilscan.js').read_text(encoding='utf-8')
    # afterReadingSaved() is shared by the phone save and the Wi-Fi-uploaded push
    assert src.count('afterReadingSaved()') >= 3
    assert 'client_recorded_at' in src
    backend = (ROOT / 'app' / 'routes' / 'api.py').read_text(encoding='utf-8')
    assert 'parse_client_time' in backend
