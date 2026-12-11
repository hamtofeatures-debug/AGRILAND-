"""Automatic verification of soil readings. A reading is 'Validated' only when ALL hold:

  1. its values pass the range / sensor checks,
  2. it came from a SoilScan: either uploaded straight to the server over the device API (Wi-Fi + device key),
     or relayed by the phone from a connected SoilScan over Bluetooth / USB together with the calibration token
     the device reported (the Master Package rule; switch it off with SOILSCAN_RELAY_VERIFY=off),
  3. that SoilScan carried a valid, unexpired calibration certificate (relayed readings: the token the device
     reports must match one),
  4. a GPS position was recorded within MAX_DISTANCE_M of the planned sampling point.

Anything else is kept as 'Provisional' (used, but flagged unverified), or 'Warning' / 'Rejected'
(not used). Typed-in readings can never be Validated automatically. A phone-relayed reading is weaker
evidence than the device's own authenticated upload: the server cannot prove the numbers really came from
the probe, only that the phone presented a registered serial and a matching calibration token. Where that
matters (for example passports shown to lenders), run with SOILSCAN_RELAY_VERIFY=off.
An administrator can still approve or reject a reading by hand.
"""
from app.services.geo_utils import MAX_DISTANCE_M

USABLE = ('Validated', 'Provisional')


def check_values(values):
    """Range / sensor checks on {field: value} using app field names. Returns (status, [notes])."""
    notes, status = [], 'Validated'
    ph, ec, moist = values.get('ph'), values.get('ec_ds_m'), values.get('moisture')
    if ph is not None and (ph < 3.5 or ph > 9.5):
        status = 'Warning'
        notes.append(f'Extreme pH ({ph:g}): check the probe and its calibration.')
    if ec is not None and ec > 8.0:
        status = 'Warning'
        notes.append(f'Very high EC ({ec:g} dS/m): salinity alert or a sensor fault.')
    if moist is not None and (moist < 0 or moist > 100):
        status = 'Rejected'
        notes.append('Moisture must be between 0 and 100 %.')
    return status, notes


def auto_verify(values, *, via_device_api, calibrated, geo):
    """Decide the quality status. `geo` is the result of geo_utils.gps_assessment()."""
    status, notes = check_values(values)
    if status in ('Warning', 'Rejected'):
        return {'status': status, 'verified': False, 'notes': ' '.join(notes)}

    reasons = []
    if not via_device_api:
        reasons.append('it was typed in or relayed by the phone, not uploaded by the SoilScan itself')
    elif not calibrated:
        reasons.append('the SoilScan has no valid calibration certificate')
    if geo.get('no_point'):
        reasons.append('it is not tied to a planned sampling point')
    elif geo['distance_m'] is None:
        reasons.append('no GPS position was recorded at the sampling point')
    elif geo['downgrade']:
        reasons.append(f'it was taken {geo["distance_m"]:.0f} m from the planned point (limit {MAX_DISTANCE_M:.0f} m)')

    notes.extend(n for n in geo['notes'] if 'accuracy' in n)
    if reasons:
        return {'status': 'Provisional', 'verified': False,
                'notes': ' '.join(['Not verified: ' + '; '.join(reasons) + '.'] + notes)}
    where = f'{geo["distance_m"]:.0f} m from the planned point'
    return {'status': 'Validated', 'verified': True,
            'notes': ' '.join([f'Verified by the system: values in range, calibrated SoilScan, taken {where}.'] + notes)}
