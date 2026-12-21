# AGRILAND Unified

Mobile-first web app for **land mapping → SoilScan readings → FAO-style suitability → enterprise plan → investment estimate → passport PDF**, with the **SPORA** assistant, an **admin panel** and an **offline-capable PWA**.

All suitability, cost, yield and ROI figures are **indicative decision support** (benchmark values in `app/data/` and `app/services/financial_engine.py`). They are not a formal land evaluation or a loan appraisal; every report says so.

## Sign-in: Google accounts only

There are **no passwords** in AGRILAND. People create their account and log in with the same "Continue with Google" button; the account is created the first time they sign in.

### One-time Google setup
1. Google Cloud Console → **APIs & Services → Credentials → Create credentials → OAuth client ID → Web application**.
2. Add your site under **Authorized JavaScript origins** (for example `http://localhost:5000` for local testing and your real `https://…` address).
3. Copy the **Client ID** into `GOOGLE_CLIENT_ID`. No client secret is needed.
4. Set `ADMIN_EMAIL` to the Google account that should administer the app. It becomes admin the next time it signs in. More admins: `ADMIN_EMAILS=a@x.com,b@y.com`. Roles cannot be changed from inside the app: only the server settings decide who is an administrator.

The server verifies every Google token itself (signature, expiry, audience, issuer), requires a verified email, and uses a one-time nonce so a captured token cannot be replayed. Accounts are bound to Google's permanent account id, so a different Google account using the same email is refused.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # set SECRET_KEY, GOOGLE_CLIENT_ID, ADMIN_EMAIL
python run.py               # http://localhost:5000  (use localhost, not 127.0.0.1, for Google Sign-In)
```

The database is created and migrated automatically on start (`AUTO_MIGRATE=1`). In production the app refuses to start without `GOOGLE_CLIENT_ID`.

### Docker

```bash
export SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
export GOOGLE_CLIENT_ID='xxxx.apps.googleusercontent.com'
export ADMIN_EMAIL='you@gmail.com'
docker compose up --build           # http://localhost:8000
```

Behind HTTPS set `SESSION_COOKIE_SECURE=1`; behind a reverse proxy set `TRUST_PROXY=1`. Gunicorn runs with `preload_app`, so migrations run once.

### Upgrading an older install

Just start the new version. Alembic upgrades the old database in place (`migrations/`) and:

* adds `plots.user_id`, `devices.owner_id`, `users.session_version` and any other missing columns;
* **deletes soil readings that were flagged simulated/demo** and drops that column;
* clears made-up device / "Factory Calibrated" claims on manual and lab readings;
* **removes every stored password** (`users.password_hash` is dropped) and adds `users.google_sub`. Existing people keep their parcels: they just sign in with the Google account that has the same email, which links the two;
* **disables the default admin accounts of older versions** (`admin@agriland.app`, `admin@agriland.local`, `admin@agriland.ug`) unless that address is your `ADMIN_EMAIL`.

Parcels created before ownership existed have no owner: only admins can see them. Assign them with SQL (`UPDATE plots SET user_id = <id> WHERE id IN (...)`) if they belong to a farmer.

Readings saved by the old demo button before the `is_simulated` flag existed cannot be told apart from real ones. Review old readings if that matters.

## Configuration

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Session signing. If unset, a random key is generated once and stored in `instance/.secret_key` |
| `GOOGLE_CLIENT_ID` | Google OAuth Web client ID (required) |
| `CLIMATE_AUTOFILL`, `CLIMATE_RETRY_HOURS` | Automatic climate from the parcel location (defaults: on, 6 h) |
| `REQUIRE_CALIBRATION`, `ARM_TTL_MINUTES`, `DEVICE_RATE_LIMIT` | SoilScan device rules (defaults: on, 15 min, 60/min) |
| `ADMIN_EMAIL`, `ADMIN_EMAILS` | Google accounts that become admins when they sign in |
| `FLASK_ENV=production` | Turns on secure cookies and HSTS by default |
| `SESSION_COOKIE_SECURE` | `1` for HTTPS-only cookies |
| `TRUST_PROXY` | `1` behind a reverse proxy |
| `APP_BASE_URL` | Public app origin used by passport QR codes and sharing; defaults to the request origin |
| `DATABASE_URL` | Defaults to SQLite in `instance/` |
| `AUTO_MIGRATE` | `0` to run `flask db upgrade` yourself |
| `MAX_PLOTS_PER_USER`, `MAX_POLYGON_POINTS`, `LOGIN_LIMIT`, `SPORA_LIMIT` | Abuse limits (see `config.py`) |
| `MISTRAL_API_KEY`, `MISTRAL_MODEL` | Optional server-side Mistral fallback for SPORA; keys never go to the browser |

## Security model

* Every parcel belongs to a user (`plots.user_id`). All parcel, soil, assessment, enterprise, sampling, climate, report, passport and SPORA-context queries go through `get_owned_plot()` / `plots_query_for_user()`; other people's parcels return 404. Admins can see everything.
* Default-deny API: login required except `/api/config`; admin routes share one gate; CSRF token (`X-CSRFToken`) on every write, including auth and admin routes.
* No passwords to steal, guess or reset. Google sign-in is throttled per IP; disabling an account signs it out everywhere immediately.
* Users cannot validate their own soil readings; only an admin can mark a reading Validated or Rejected, and rejected readings are ignored by assessments.
* Server-side validation of geometry (area is computed by the server), soil ranges, texture/drainage lists, crops, currencies and text lengths.
* Strict CSP (`script-src 'self'`), no inline scripts, all libraries served from `/static/vendor/` (Bootstrap, Leaflet, Font Awesome, html5-qrcode with their licences). Security headers on every response.
* The service worker never caches `/api/`. Offline writes are queued in a per-user IndexedDB that is wiped on logout.

## SoilScan devices, calibration and verified readings

Devices register with a per-device key and upload readings over Wi-Fi to the sampling point the phone armed; administrators calibrate each device with a certificate; readings are verified automatically (calibration, GPS within 50 m of the point, value ranges). Parcel soil is the median over its sampling points, and the assessment also uses rainfall and soil depth. Full guide, firmware and API: **[docs/SOILSCAN.md](docs/SOILSCAN.md)** and `firmware/soilscan_esp32/`.

## Climate from the parcel location

When a parcel is saved, its climate (annual rainfall, average / min / max temperature, rainy months, longest dry spell) is fetched automatically for the parcel's centre from **NASA POWER long-term averages** (no API key). The server needs outbound HTTPS to `power.larc.nasa.gov`.

It follows the same rules as the Master Package: **nothing is ever guessed**. If the service cannot be reached, or its reply fails the checks (missing data, inconsistent units, unrealistic values), the climate stays **"Not available"** and the parcel is saved anyway. Every value shows its source (`NASA POWER long-term average (about 55 km grid)`, `Entered by user`, or `Mixed`). Values the farmer types are never overwritten unless they confirm *Replace*. The data describes the **region** (a grid of about 55 km), not the parcel, and the app says so; farmers who know their local rainfall should enter it.

* Assess tab → **Climate of this parcel**: *Fill from location* (retry any time) or *Enter my own*.
* The assessment retries once, at most every `CLIMATE_RETRY_HOURS` (6), if rainfall is still missing.
* `CLIMATE_AUTOFILL=0` switches it off. "Rainy month" means at least 50 mm.
* Check the connection from the server: `python -c "from app import create_app; from app.services.climate import fetch_power_climatology as f; create_app(); print(f(2.77, 32.30))"`.

## Regional soil cross-check and recommendations

The Results screen can **Check with SoilGrids** to compare the parcel's pH and texture with a regional SoilGrids estimate. The cross-check sends the parcel centre coordinates to SoilGrids; AI recommendation prompts do not receive coordinates. The service validates response scaling and plausible ranges, classifies sand/silt/clay, and saves the comparison. SoilGrids describes the surrounding region, not the exact parcel: a consistent result is supporting evidence, **not** SoilScan or laboratory validation. A missing, malformed, or unavailable response is shown as unavailable rather than guessed.

**Get AI recommendations** uses the same server-side Gemini → Groq → Mistral provider chain as SPORA. It sends only a short farm-data summary, not the parcel name, account identity, location names, or map coordinates. Recommendations are cached per assessment. If AI is unavailable or its limit is reached, AGRILAND shows clearly labelled built-in agronomy guidance instead. AI usage limits are configurable with `RECOMMENDATION_AI_PER_MINUTE` (5) and `RECOMMENDATION_AI_DAILY_LIMIT` (20); SoilGrids requests use `REGIONAL_CHECK_PER_MINUTE` (10) and `REGIONAL_CHECK_TIMEOUT` (10 seconds).

The Land Passport and its PDF include **Regional cross-check** and **Recommendations** sections, including the AI/built-in label and the regional-evidence caveat.

## Farmer flow (same order as the Master Package)

1. **Continue with Google** (this creates the account the first time)
2. **Map** the parcel (corners or GPS, name, sub-county). When you tap *Save parcel* the **Sampling plan opens automatically**
3. **Sampling plan**: *Generate grid plan*, then for each point *Record reading* (SoilScan over Wi-Fi, or typed by hand with a GPS location check), or *Soil details* to type what you know for the whole parcel (empty boxes stay "Not available"; typed values are marked not verified)
4. **Suitability**: needs pH, moisture, texture and at least two of N/P/K; shows the factor checklist, score, limiting factors and the other crops assessed
5. **Enterprise** plan
6. **Investment**: cost, revenue, profit chart, ROI, payback and the Invest / Proceed with caution / Do not invest rule
7. **Passport**: verified stamp, a scannable QR code and link to the AGRILAND app, PDF download, sharing, and assessment history. The PDF includes an AGRILAND logo, rectangular QR-style stamp, logo-centered app-access QR code, a local parcel map with reference center coordinates, soil flags, ROI chart, feasibility/action notes, and a latest-result-per-crop comparison with each assessment’s main limiting factor; owner, location names, and detailed enterprise notes are omitted. Set `APP_BASE_URL` to the public app origin so scanned codes work after deployment. **Reports** lists one card per parcel; tapping a farm on Home opens its **parcel** screen with a tile for every step

Scan (SoilScan registration) is available at any time from the bottom bar.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # tests: engines, validation, auth, CSRF, ownership, devices, calibration, verification, frontend, migrations
flask db migrate -m "change" # after editing models
flask db upgrade
```

Benchmark values live in `app/data/suitability_thresholds.json` (rating thresholds), `CROP_REQUIREMENTS` in `app/services/suitability_engine.py` and `CROP_BENCHMARKS` in `app/services/financial_engine.py`. Review them with local extension officers and current market prices before relying on the output.

## SPORA photos and videos

The **+** in SPORA's message box attaches up to 4 photos or videos (camera, gallery or video). Photos are shrunk and saved as JPEG on the phone before upload; the server checks the real file type (JPEG/PNG/WebP photos, MP4/MOV/WebM videos), stores files outside the web root under `instance/spora_uploads/<user>/` and serves them only to their owner at `/media/spora/<id>`. Deleting a chat, or logging out of a temporary chat, deletes its files. SPORA cannot look inside pictures yet; it says so and asks the farmer to describe what they see.

Settings (environment): `SPORA_MAX_IMAGE_MB` (10), `SPORA_MAX_VIDEO_MB` (25), `SPORA_MAX_STORED_ATTACHMENTS` (200 per user), `SPORA_UPLOAD_DIR`. If you run behind nginx, allow request bodies of at least the video limit (`client_max_body_size 30m;`). Run `flask db upgrade` once (migration 0006).

## SPORA is connected to the whole journey

SPORA reads the farmer's own data (parcel, soil and how far to trust it, rainfall, sampling progress, suitability, enterprise, investment) and works out the next step of the journey. With no parcel open it talks about the newest one. Answers quote the real numbers (for example the ROI and cost of the last calculation) and never invent any. Under an answer, buttons open the matching screen (sampling plan, suitability, enterprise, investment, passport). In the other direction, the parcel, sampling, investment and results screens have an **Ask SPORA** button that opens SPORA with the question already sent. The globe icon is used for SPORA on the Home tile and the floating button.

## SPORA's AI brain (from the Spora AI starter project)

SPORA can answer with **Google Gemini** (photos too), then fall back to **Groq** and **Mistral AI** (text only). Set `GEMINI_API_KEY` (and optionally `GROQ_API_KEY` + `GROQ_MODEL`, or `MISTRAL_API_KEY` + `MISTRAL_MODEL`) in the environment, set `GEMINI_MODEL` to a model your Google AI Studio project can use, run `flask db upgrade` (migration 0007) and install `requirements.txt`. With no key, or if a provider fails, SPORA keeps answering from its built-in knowledge, so farmers are never left without an answer.

How the starter was adapted: it used a shared demo user, a separate SQLite file, no login, no CSRF and no limits. Here the AI sits behind AGRILAND's login and CSRF, chats are stored in the existing database, each farmer is capped (`SPORA_AI_PER_MINUTE`, `SPORA_AI_DAILY_LIMIT`), keys never reach the browser, and provider errors are logged on the server but never shown to the farmer.

What the provider receives: the question, the last 12 messages of the chat, photos attached to that message (Gemini only), and a short summary of the farmer's own data (area, sub-county/region, soil values and whether they are verified, rainfall, suitability, enterprise, investment). It does **not** receive the parcel name, map coordinates, name or e-mail. SPORA shows the farmer a note saying an AI service is used. Review Google's and Groq's current data-use terms for your plan before going live: free tiers may use submitted content to improve their models, and quotas and model names change.

Not brought over: the starter's specialist pages (Crop Doctor, Market Intelligence, Weather and so on) are placeholder cards with no data behind them, so they are not in the app. Photo questions already work as a Crop Doctor through the **+** button.

## SPORA chats

A chat is saved only when the first message is sent: opening SPORA, tapping **New chat** or **Temporary chat** saves nothing, and empty chats left by older versions are removed automatically. In the menu every chat has a trash button, and **Delete all chats** removes everything. Deleting a chat also deletes the photos and videos in it. Temporary chats are removed when you log out.

## Settings and deleting parcels

The gear in the top-right of the app bar opens **Settings** (separate from Profile): Theme Mode (Light/Dark, remembered on the phone), Language (English only for now), Notifications (show reminders on Profile; notify when offline saves are synced), Location (pre-fills country and district for new parcels), Privacy (what is kept, how SPORA answers, delete all SPORA chats) and About (version from `APP_VERSION`, default 1.0.0). These preferences are stored on the device only.

**Delete a parcel** from its parcel screen (*Delete this parcel*) or from a Reports card (*Delete*). It asks first, then removes the parcel with its sampling points, soil readings, climate, crop results, enterprise plan and investment (`DELETE /api/plots/<id>`). Only the owner can delete; administrators can read other farmers' parcels but not delete them. SPORA chats about the parcel are kept and simply stop pointing at it.

## SoilScan in Settings (Bluetooth, USB, Wi-Fi)

**Settings > SoilScan** holds everything about the device, using the Master Package's own wording: connection status with the calibration badge, *Connect by Bluetooth* / *Connect by USB*, a *Test connection* that reads one sample without saving, the four *How to connect* steps, *Register a device* (the key is shown once), *Your devices* cards with the calibration messages, the connectivity modes table, the firmware `SETTINGS` block filled with your serial, server address and new key, preferences (default connection, measurement mode, "Save automatically after Read all"), troubleshooting, *Forget device*, and for administrators *Calibrate this device*.

There is **one live connection** for the whole app. It stays open while you move between screens; a reload or logout drops it. A green or red dot on the header gear shows connected or needs attention. The **Soil screen** shows a chip such as `SCAN-0001 · Bluetooth · Calibrated`, the *Read all four* grid (pH, EC, NPK, Moisture; a value is accepted only when three reads agree), the GPS point and distance, and *Save Reading*. Typed entry stays below as the fallback and is always *not verified*. The admin calibration wizard uses the same connection.

Right after connecting, the app sends the serial and the calibration token the device reports to `POST /api/devices/link-check`. A serial that is not registered to you, or is registered to someone else, is disconnected with a clear message. An uncalibrated or expired device stays connected (so an administrator can calibrate it), is flagged red, and its readings are refused (`device_not_calibrated`). The farmer is alerted when the calibration of one of their SoilScans is about to expire or has expired.

**Verification of relayed readings.** A reading relayed over Bluetooth/USB with a matching calibration token, in range and within 50 m of the planned point, is *Verified* (Master Package rule), and its note says it was relayed by the phone. This is weaker evidence than the SoilScan's own upload over Wi-Fi, because the server cannot prove the numbers came from the probe. Set `SOILSCAN_RELAY_VERIFY=off` for the strict rule (only the Wi-Fi/device-key upload can be Verified). `REQUIRE_CALIBRATION=0` still switches the calibration check off for development.

iPhone cannot use Bluetooth or USB from Safari: the buttons are disabled with "Not supported on iPhone: use Wi-Fi mode." Bluetooth, USB and GPS need HTTPS (or localhost) and Chrome or Edge. Not tested here: a real SoilScan on Android Chrome over HTTPS.

While SPORA is working on an answer, the chat shows a small animation: a few tiny dots in a line organise themselves into SPORA's globe, join up, then loosen back into a line, until the answer is displayed. People who ask their phone for reduced motion get the finished globe, still.
