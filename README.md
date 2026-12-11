# AGRILAND Unified

Mobile-first web app for **land mapping → SoilScan readings → FAO-style suitability → enterprise plan → investment estimate → passport PDF**, with the **SPORA** assistant, an **admin panel** and an **offline-capable PWA**.

All suitability, cost, yield and ROI figures are **indicative decision support** (benchmark values in `app/data/` and `app/services/financial_engine.py`). They are not a formal land evaluation or a loan appraisal; every report says so.

## Sign-in: Google accounts only

There are **no passwords** in AGRILAND. People create their account and log in with the same "Continue with Google" button; the account is created the first time they sign in.

### One-time Google setup
1. Google Cloud Console → **APIs & Services → Credentials → Create credentials → OAuth client ID → Web application**.
2. Add your site under **Authorized JavaScript origins** (for example `http://localhost:5000` for local testing and your real `https://…` address).
3. Copy the **Client ID** into `GOOGLE_CLIENT_ID`. No client secret is needed.
4. Set `ADMIN_EMAIL` to the Google account that should administer the app. It becomes admin the next time it signs in. More admins: `ADMIN_EMAILS=a@x.com,b@y.com`, or promote people in the Admin screen.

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
* **moves finance figures out of assessments into the new Investment step** (labelled UGX, which is what they always were) and gives every existing parcel a parcel code;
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
| `DATABASE_URL` | Defaults to SQLite in `instance/` |
| `AUTO_MIGRATE` | `0` to run `flask db upgrade` yourself |
| `MAX_PLOTS_PER_USER`, `MAX_POLYGON_POINTS`, `LOGIN_LIMIT`, `SPORA_LIMIT` | Abuse limits (see `config.py`) |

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

## SPORA, the farm assistant (local, no external AI)

SPORA answers on the server with its own rules. Nothing is sent to an outside AI service, so it works offline from the internet and costs nothing per question.

* **Understands whole words**, not fragments ("elephant" is not "ph", "training" is not "rain"), tolerates crop typos ("casava"), and remembers the conversation: "Is land good for rice?" then "and for cassava?" works.
* **Knows your parcel**: the workflow step, soil (with how many readings are verified), climate and its source, saved assessments, investment, enterprise plan and your devices. It quotes real numbers and says "not available" instead of inventing any.
* **Judges any crop live** on your soil and rainfall with the same engine as the Suitability screen (`evaluate_suitability`), so SPORA and the app never disagree. "Which crop is best?" ranks all crops.
* **Honest about data**: it says when readings are not verified, when rainfall is a regional average, and when crop ranges are unreviewed.
* **Safe**: it never gives amounts for lime, fertiliser, seed or sprays, never names chemicals, and sends pest and disease questions to the extension officer. It cannot see photos and says so.
* **Feedback**: a 👍/👎 under every answer. *Admin* gets `GET /api/admin/spora/stats`: counts only (answers, share not understood, thumbs by topic). Chat text is never exposed.
* Code: `app/services/spora_ai.py` (answers), `spora_text.py` (matching), `spora_knowledge.py` (fixed facts); `tests/test_spora.py` has about 150 question-to-topic cases, grounding, follow-up, safety and suggestion-chip checks.
* Not included: local languages (Acholi, Luganda) and voice. Those need either a translation service or a lot of reviewed vocabulary.

## The workflow (same chronological order as the Master Package)

Every parcel moves through nine steps, shown as a step bar on each screen and on the home page (green = done, amber = done with a caveat, outlined = your next step, dashed = needs an earlier step):

| # | Step | Done when |
|---|---|---|
| 1 | **Map boundary** | the parcel is drawn and saved (with district, sub-county, parish, village); it gets a parcel code like `P-GULU-3F9A` and a reference `AGR-GUL-1B2C3D` |
| 2 | **Sampling plan** | sampling points are planned on the map |
| 3 | **Soil survey** | readings exist with pH, moisture, texture and at least two of N, P, K (SoilScan over Wi-Fi, or typed) |
| 4 | **Soil quality check** | every reading is verified automatically (amber if some are not: results are flagged, nothing is blocked) |
| 5 | **Climate** | rainfall known: filled from the location, or entered |
| 6 | **Suitability** | an FAO assessment for a crop has been run (needs step 3) |
| 7 | **Enterprise** | the farm enterprise plan is saved (needs step 6) |
| 8 | **Investment** | cost, revenue, ROI, payback and a recommendation are calculated for an assessed crop (needs step 6) |
| 9 | **Passport** | all of 6 to 8 are done; the PDF passport can be downloaded at any time and lists what is still missing |

Statuses are computed from the parcel's real data on every request (nothing is stored), so the bar can never go stale. The server enforces the dependencies: no suitability without soil data, no enterprise or investment without a suitability assessment.

**Investment** is its own step, as in the Master Package. Figures are benchmark estimates in **UGX** (there is no currency conversion, so no currency picker). The recommendation uses the Master Package's rule of thumb: *Invest* if ROI is at least 25 % and payback is within 3 years, *Do not invest* if ROI is zero or negative or the land is class N, otherwise *Proceed with caution*.

## Farmer flow

1. **Continue with Google** (this creates the account the first time)
2. **Map** the parcel and fill in its location; climate is fetched automatically; **plan sampling points**
3. **SoilScan** (optional): register your device and copy its key
4. **Soil**: pick a point, tap *Connect SoilScan* and press the device button (or type a reading: it is used but marked not verified)
5. **Climate**: check or correct rainfall and temperature
6. **Suitability**: choose a crop
7. **Enterprise**, then **Investment**, then **Passport** (PDF)

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # tests: engines, validation, auth, CSRF, ownership, devices, calibration, verification, frontend, migrations
flask db migrate -m "change" # after editing models
flask db upgrade
```

Benchmark values live in `app/data/suitability_thresholds.json` (rating thresholds), `CROP_REQUIREMENTS` in `app/services/suitability_engine.py` and `CROP_BENCHMARKS` in `app/services/financial_engine.py`. Review them with local extension officers and current market prices before relying on the output.
