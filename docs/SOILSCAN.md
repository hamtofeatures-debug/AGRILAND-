# SoilScan: devices, calibration and verified readings

## How a reading becomes "Verified"
A reading is **Validated** (shown as *Verified*) only when all four hold:

1. its values are in range (pH 3.5 to 9.5, EC at most 8 dS/m, moisture 0 to 100 %);
2. it was **uploaded by the SoilScan itself** over Wi-Fi with the device key (typed or phone-relayed readings can never be verified automatically);
3. that SoilScan reported the token of a **passed, unexpired calibration certificate**;
4. the phone's GPS position, recorded when you tapped *Connect SoilScan*, is within **50 m** of the planned sampling point.

Anything else is **Provisional** (used, but flagged "not verified", with the reason shown). Extreme values become **Warning** and are not used. An administrator can still approve or reject a reading by hand.

The parcel's soil profile used for the assessment is the **median over its sampling points** (newest usable reading per point), so one odd point cannot swing the result.

What this does *not* prove: the system trusts the device owner not to modify their own firmware. The key and certificate show the upload came from a registered, calibrated device and where the phone was; they cannot prove the probe was physically in the soil.

## Set up a device (farmer)
1. **Scan** tab → type or scan the serial → *Register device*. The **device key** (`agl_...`) is shown **once**; copy it.
2. In `firmware/soilscan_esp32/soilscan_esp32.ino` set `DEVICE_SERIAL`, `DEVICE_KEY`, `SERVER_URL` (must be reachable from the device: LAN IP or an `https://` address), `WIFI_SSID` / `WIFI_PASSWORD`. Do not commit a firmware file that contains real credentials. Lost key: *New key* on the device card (the old one stops working).
3. An administrator calibrates the device (below). Until then its uploads are refused (`403 not_calibrated`).

## Take a verified reading
Soil tab → choose the **sampling point** → stand on it → **Connect SoilScan** (the phone sends its GPS fix and "arms" the device for one reading, for 15 minutes) → press the button on the SoilScan. The reading appears on the screen with its result. One tap = one reading.

## Calibrate (administrator)
Admin tab → *SoilScan calibration* → **Calibrate** on the device.

1. Choose what to calibrate (pH, EC, moisture, NPK) and how many days the certificate lasts (default 30).
2. **Standards**: for each measurement take at least 2 fresh standards with known values (pH buffers 4.01 / 7.00 / 10.01, EC 0.084 / 1.413 / 12.88 dS/m, ...), enter the known value and the **raw** reading. Connect over USB or Bluetooth (Chrome/Edge on HTTPS or localhost) to read the values automatically, or type them.
3. **Compute correction**: least-squares gain and offset. Store it in the SoilScan: automatically over the connection, or send the shown `CALSET` / `CALTOKEN` / `CALGET` lines and paste the device's reply. The server checks that the device really stored the correction (this also voids the device's previous certificate).
4. **Check points**: measure *different*, fresh standards. Each must be within the tolerance (pH ±0.05, EC ±0.05 dS/m, moisture ±0.5 %, NPK ±5 ppm by default).
5. **Finish**: pass issues the certificate; fail leaves the device uncertified.

## Device API (used by the firmware)
`POST /api/v1/soilscan/sync` with header `X-Device-Key` (or `Authorization: Bearer`), JSON body:

```json
{"device_id":"SOILSCAN-MINI-0042","firmware_version":"v1.3.0","measurement_mode":"Direct Probe",
 "ph":6.4,"ec_ds_m":0.45,"moisture_pct":23.5,"temperature_c":26,
 "nitrate_n_ppm":14,"phosphorus_ppm":9,"potassium_ppm":120,"cal_token":"a1b2c3d4"}
```

| Status | Meaning |
|---|---|
| 201 | saved (`quality_status`, `verified`, `notes` in the reply) |
| 400 | bad or out-of-range values, or no values |
| 401 | missing / wrong key |
| 403 | `not_calibrated` (no valid certificate), device disabled, owner disabled |
| 409 | `not_armed`: no sampling point armed (tap *Connect SoilScan* in the app) |
| 429 | too many uploads (60 per minute per device) |

`POST /api/v1/soilscan/ping` checks the key. Settings: `REQUIRE_CALIBRATION` (default on), `ARM_TTL_MINUTES` (15), `DEVICE_RATE_LIMIT` (60).

## Suitability: rainfall and depth
Rainfall now comes from the parcel's location automatically (see the README, *Climate from the parcel location*), or from the farmer. The assessment also rates **rainfall** (annual mm against the crop's window) and **soil depth** (cm against the crop's minimum rooting depth) when they are known, on top of the six FAO land qualities. Missing ones are listed ("6 of 8 land qualities rated, not available: rainfall, soil depth"), never guessed. Ranges live in `app/data/crop_climate.json`. Maize, Rice, Soybeans and Robusta Coffee use the values from the AGRILAND Master Package; **Beans, Wheat and Cassava use general ranges that have not been reviewed**, and the result says so. Confirm them with an extension officer and set `"reviewed": true`.
