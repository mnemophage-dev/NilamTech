# NilamTech - Technical Documentation

> **For developers and maintainers.** For the farmer-facing guide to the service, see [README.md](../../README.md).
> This file holds the technical details: setup, data pipeline, forecasting, deployment, admin tools and troubleshooting.

NilamTech forecasts mandi (wholesale market) prices for Tamil Nadu crops, per district where there is enough
data, using ARIMA models. It recommends which crops look worth sowing in their sowing season, fitted to the
farmer's district and soil, and texts registered farmers.

This document explains how everything works and how to change it. Sections:

1. [Quick start](#1-quick-start)
2. [Daily workflow and the virtual environment](#2-daily-workflow-and-the-virtual-environment)
3. [Project layout](#3-project-layout)
4. [Configuration (.env)](#4-configuration-env)
5. [Database tables](#5-database-tables)
6. [The data pipeline and adding new CSV data](#6-the-data-pipeline-and-adding-new-csv-data)
7. [The forecasting engine](#7-the-forecasting-engine)
8. [Recommendations](#8-recommendations)
9. [Pages, views and URLs](#9-pages-views-and-urls)
10. [The 3-step registration](#10-the-3-step-registration)
11. [SMS alerts](#11-sms-alerts)
12. [Front end: CSS, fonts, JavaScript, animations, images](#12-front-end)
13. [Admin accounts, staff area and the Django admin](#13-admin-accounts-staff-area-and-the-django-admin)
14. [Troubleshooting](#14-troubleshooting)
15. [Known limitations and to-do list](#15-known-limitations-and-to-do-list)
16. [Command cheat sheet](#16-command-cheat-sheet)
17. [Deploying on Render + Neon](#17-deploying-on-render--neon)

---

## 1. Quick start

**You need:** Python 3.10 or newer, and PostgreSQL installed and running. (The website uses
PostgreSQL. Python alone is not enough.)

### Setup steps (manual)

There is no one-shot setup script in the repository. Run these commands from the project folder:

```bash
# 1. virtual environment and packages
python -m venv .venv                              # Windows: py -m venv .venv
.venv\Scripts\Activate.ps1                        # macOS/Linux: source .venv/bin/activate
pip install -r requirements-pipeline.txt          # includes requirements.txt (web + forecasting + Twilio)

# 2. configuration
cp .env.example .env                              # Windows: copy .env.example .env
# edit .env: set DJANGO_SECRET_KEY and POSTGRES_PASSWORD
python -c "import secrets; print(secrets.token_urlsafe(50))"    # a good secret key

# 3. database (psql as the postgres admin user)
#   CREATE USER nilamtech WITH PASSWORD '<POSTGRES_PASSWORD from .env>';
#   CREATE DATABASE nilamtech OWNER nilamtech;

# 4. data and forecasts
python scripts/clean_data.py
python manage.py migrate
python manage.py import_market_data
python manage.py run_forecasts
python manage.py create_first_admin               # one Owner: email + password + authenticator app (TOTP)
python manage.py runserver
```

The database user and name default to `nilamtech` (they live in `.env` as `POSTGRES_USER` /
`POSTGRES_DB`). They are internal names and never shown to visitors. If you already created an
older database with different values, either change `POSTGRES_USER` / `POSTGRES_DB` in `.env` to
match it or create a role/database with the names in `.env`.

Open <http://127.0.0.1:8000/>. Admins sign in at <http://127.0.0.1:8000/staff/login/> with email, password and
an authenticator code (any browser works); Owners can then open the Django database admin at
<http://127.0.0.1:8000/admin/>. Accounts, invites, roles, data storage and deletion are documented in
[docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md).

---

## 2. Daily workflow and the virtual environment

A virtual environment ("venv") is a private folder (`.venv/`) holding this project's Python
packages, so they do not clash with other projects. It is created once. After that you only
**activate** it at the start of a work session and **deactivate** it at the end.

| | Windows (PowerShell) | Windows (cmd) | macOS / Linux |
|---|---|---|---|
| **Enter** (activate) | `.venv\Scripts\Activate.ps1` | `.venv\Scripts\activate.bat` | `source .venv/bin/activate` |
| **Exit** (deactivate) | `deactivate` | `deactivate` | `deactivate` |

When active, your terminal prompt starts with `(.venv)`. You can enter and exit as many times
as you like; nothing is lost. Each **new terminal window starts outside** the venv, so activate
again in every new window.

Typical session:

```bash
cd nilamtech
source .venv/bin/activate          # (.venv) appears in the prompt
python manage.py runserver         # work... Ctrl+C stops the server
deactivate                         # prompt returns to normal
```

Shortcuts:

- **No activation needed:** call the venv's Python directly, e.g.
  `.venv/bin/python manage.py runserver` (Windows: `.venv\Scripts\python manage.py runserver`).
- **PowerShell says "running scripts is disabled":** run once
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or use cmd instead.
- **VS Code:** pick the interpreter (Ctrl+Shift+P, "Python: Select Interpreter", `.venv`) and new
  terminals activate it automatically.
- **Broken venv:** delete the `.venv/` folder and repeat the venv/install steps in section 1.
- Never commit `.venv/` or `.env` to git (`.gitignore` already excludes both).

---

## 3. Project layout

```
nilamtech/
|-- manage.py                      Django's command-line entry point
|-- requirements.txt               all runtime packages (Django, psycopg, pandas, numpy, statsmodels, pyotp, Twilio, gunicorn, whitenoise)
|-- requirements-pipeline.txt      local shortcut that installs requirements.txt (kept for older instructions)
|-- render.yaml                    Render blueprint: web service + daily purge + monthly forecast/SMS cron jobs
|-- pyproject.toml                 Ruff linter configuration
|-- .github/workflows/ci.yml       CI: Django checks, migrations check, Ruff, tests
|-- .env.example                   template for .env (secrets, DB, OTP, Twilio, CRON_SECRET, ALERT_WEBHOOK_URL)
|-- README.md                      short readme
|-- docs/technical/DOCUMENTATION.md  this file
|-- docs/DATA_AND_ACCOUNTS.md      data storage, admin accounts and deletion policy
|-- data/
|   |-- raw/*.csv                  AgMarknet district-level exports exactly as downloaded (cereals, pulses ...)
|   `-- clean/                     tn_district_clean.csv (cleaned output) + dropped_rows.csv (audit of removed rows)
|-- scripts/
|   |-- clean_data.py              raw AgMarknet CSVs -> one clean CSV (+ report of what was dropped)
|   `-- forecast_arima.py          forecasts from the clean CSV alone, no database needed
|-- nilamtech/                     Django project config
|   |-- settings.py                reads .env; database, apps, static files, Twilio
|   |-- urls.py                    /admin/ (behind staff sign-in) plus everything in market/urls.py
|   |-- test_settings.py           SQLite test settings (python manage.py test --settings=nilamtech.test_settings)
|   `-- wsgi.py                    entry point for production servers
`-- market/                        the one Django app that holds everything
    |-- models.py                  database tables (section 5)
    |-- forms.py                   registration, OTP, phone-start, profile-edit and data-request forms
    |-- views.py                   public pages, OTP verification, scheduler endpoints, Twilio webhooks
    |-- urls.py                    URL -> view table
    |-- staff.py                   staff sign-in/forgot-password/invites, admin/farmer requests, crop-data review (pyotp TOTP)
    |-- otp.py                     SMS OTP issue/verify/deliver (HMAC hash, console/locmem/Twilio backends)
    |-- ratelimit.py               database-backed fixed-window rate limiter
    |-- admin.py                   what the /admin/ site shows
    |-- forecasting.py             the ARIMA engine + recommendation logic (pure pandas/statsmodels, no Django)
    |-- growth_data.py             days-to-harvest + English/Tamil names for each crop
    |-- crop_profiles.py           sowing windows and soil suitability for each crop (loaded into 2 tables)
    |-- districts.py               the 38 Tamil Nadu districts + the different spellings AgMarknet uses
    |-- picks.py                   chooses which recommendations to show / text for a district and soil
    |-- sms.py                     builds/sends SMS, appends STOP notice, validates Twilio webhook signatures
    |-- chatbot.py                 rule-based assistant answers (English/Tamil)
    |-- management/commands/       import_market_data, run_forecasts, send_alerts,
    |                              reset_market_data, seed_crop_profiles, create_first_admin,
    |                              purge_expired_data
    |-- migrations/                database change history (0001 initial, 0002 land + terms,
    |                              0003 district-level data, 0004 sowing seasons + soils,
    |                              0005 staff/invites/batches/deletion records, 0006 batch review audit,
    |                              0007-0008 self-service deletion, 0009 phone verification + rate limits,
    |                              0010 recommendation uncertainty fields)
    |-- templates/market/          HTML pages (section 9)
    |-- tests/                     automated tests (staff auth, crop-data admin, privacy/retention, OTP, tasks, webhooks)
    `-- static/market/             style.css, app.js, img/ (section 12)
```

---

## 4. Configuration (.env)

Settings are read from `.env` (loaded in `nilamtech/settings.py`). Never share this file.

| Variable | Meaning | Default |
|---|---|---|
| `DJANGO_DEBUG` | `1` for development, `0` for a live server (fail-closed if unset) | `0`; `.env.example` sets `1` for local work |
| `DJANGO_SECRET_KEY` | long random string; **required** (always) | none |
| `DJANGO_ALLOWED_HOSTS` | comma-separated domain names the site may be served on | `nilamtech.onrender.com,localhost,127.0.0.1` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | comma-separated full origins, e.g. `https://nilamtech.onrender.com` (needed behind HTTPS in production) | empty |
| `DATABASE_URL` | Neon pooled PostgreSQL URL (used on Render instead of `POSTGRES_*`; remote hosts default to `sslmode=require`) | unset |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | local PostgreSQL connection (or hosted without `DATABASE_URL`) | `nilamtech`, `nilamtech`, empty, `localhost`, `5432` |
| `CRON_SECRET` | Bearer token for all `/tasks/*` POST endpoints (`purge-expired-data`, `run-forecasts`, `send-alerts`, `monthly`); all are disabled (404) when empty, and GET is rejected (405) | empty |
| `ALERT_WEBHOOK_URL` | optional URL that receives a small JSON body (`{"task", "error", "text", "content"}`; `text`/`content` fit Slack/Discord incoming webhooks) when a scheduled task or management command fails | empty |
| `OTP_BACKEND` | `twilio` sends verification codes by SMS; `console` writes them to the log (local development); tests use `locmem` | `console` when `DEBUG=1`, else `twilio` |
| `RENDER_EXTERNAL_URL` | set automatically by Render; its host is trusted for `ALLOWED_HOSTS` / CSRF | unset |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Twilio login (also used to validate webhook signatures) | empty |
| `TWILIO_MESSAGING_SERVICE_SID` or `TWILIO_FROM_NUMBER` | the sender; the service SID is preferred | empty |
| `TWILIO_STATUS_CALLBACK_URL` | public URL for Twilio delivery-status callbacks (`https://<host>/sms/status/`); set as the SMS status callback | empty |
| `TWILIO_INBOUND_WEBHOOK_URL` | documented public URL for inbound messages (`https://<host>/sms/inbound/`); configure it in the Twilio console | empty in `.env`, set in Render |

Other settings in `nilamtech/settings.py`: `OTP_EXPIRY_SECONDS` (600), `OTP_MAX_ATTEMPTS` (5), `RATE_LIMITS`
(scopes `account`, `register`, `edit`, `assistant`, `staff_login`, `sms_webhook` as `(max, seconds)` tuples),
`SMS_RETENTION_DAYS` (50), `ACCOUNT_DELETION_GRACE_DAYS` (14).

---

## 5. Database tables

Defined in `market/models.py`. A "district" value is always a canonical name from `market/districts.py`
(for example `Kanyakumari`, never AgMarknet's `Kannyiakumari`). The empty string `""` means **Tamil Nadu-wide**
and only appears in forecast and recommendation rows.

| Table (model) | One row is... | Key fields |
|---|---|---|
| `Crop` | one commodity | `name` (exact AgMarknet spelling), `display_name`, `display_name_ta`, `avg_growth_days`, `is_forecastable` |
| `CropSeason` | one sowing window of a crop (a crop can have several) | `crop`, `name` (e.g. Kuruvai), `sow_start_month`, `sow_end_month` (1-12; may wrap the year end, e.g. 12 to 1) |
| `CropSoil` | how well a crop grows on one soil type | `crop`, `soil` (red, black, alluvial, sandy, clay, laterite), `fit` (`best` or `suitable`). A soil with no row counts as poorly suited |
| `MarketRecord` | one crop, in one district, in one month | `crop`, `district`, `month` (1st of month), `arrival_qty_mt` (tonnes), `modal_price` (Rs/quintal). Unique per crop+district+month |
| `ForecastRun` | one execution of `run_forecasts` | `created_at`, `data_through`, `horizon_months`, `skipped` (why series were skipped) |
| `Forecast` | one forecast month for one crop, area and metric in a run | `district` (`""` = Tamil Nadu-wide), `metric` (`modal_price` or `arrival_qty`), `target_month`, `value`, `lower`, `upper`, `arima_order`, `aic`, `backtest_mape` |
| `Recommendation` | one suggested crop for one area in a run | `district`, `rank` (within that area), `season`, `sow_month`, `harvest_month`, `expected_price`, `baseline_price`, `gain_pct`, `price_low` / `price_high` (80% interval at harvest; null on older rows), `arrivals_change_pct` (statewide forecast arrivals at harvest vs recent average; null when unavailable) |
| `Farmer` | one registered person | see below |
| `PhoneVerification` | one phone-ownership OTP request | `phone`, `purpose` (`register` / `account` / `edit`), `action` (stop/delete/recover/edit), HMAC-SHA256 `code_hash`, `created_at`, `expires_at`, `consumed_at`, `attempts`. Codes are single-use, expire after 10 minutes and allow 5 attempts; expired rows are purged |
| `RateLimitBucket` | one fixed-window rate-limit counter | `key` (scope + client IP or identity), `window_start`, `count`. Old buckets (>1 day) are purged |
| `SMSLog` | one SMS to one farmer for one run | `body`, `status`, `twilio_sid`, `error`. Unique per farmer+run, which prevents double-texting. **Deleted 50 days after sending** by `purge_expired_data` (or immediately when the farmer is deleted) |
| `StaffProfile` | one admin's role and second factor | links `auth.User` to role (`owner` or `data`), TOTP authenticator secret, last used code step, failed attempts, lock time. Deleted when the admin is removed |
| `AdminInvite` | one admin invitation | email, role, SHA-256 hash of the single-use code, creator, 48-hour expiry, used time. Unused expired invites are purged; email is cleared on use |
| `PendingBatch` | one cleaned crop-data upload/manual row waiting for a decision | source name, cleaned rows, dropped-row counts, status, submitter and reviewer with timestamps. Contains crop data only, never personal data |
| `DeletionRecord` | proof that a farmer or admin deletion was carried out | kind (`farmer` / `admin`), reason, admin (empty for self-service), time. No personal details |

Full data inventory, retention periods, admin roles and deletion procedures: [docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md).

**Why sowing windows and soils are separate tables:** one crop has several seasons and several soils, so a
single column could not hold them cleanly. Separate tables can also be edited row by row in `/admin/` (open a
crop and use the inline tables), and queried (for example "all crops that suit black soil").

**`Farmer` fields**

- Step 1: `name`, `phone` (stored as `+91XXXXXXXXXX`, unique), `language` (`en` / `ta`)
- Step 2: `district`, `village`, `land_area`, `land_unit` (acre / cent / hectare), `soil_type`,
  `irrigation`, `crops_of_interest` (empty means "all crops")
- Step 3: `sms_consent`, `terms_accepted_at`, `terms_version`
- Housekeeping: `is_active`, `registered_at`
- Pending deletion: `deletion_requested_at`, `deletion_scheduled_for` (14 days after the request),
  `deletion_token` (recovery link) and `sms_consent_before_deletion` (restored if recovered; all cleared on recovery
  or when the farmer is purged)

Forecast runs are never overwritten. Each run adds new rows, so you keep a history. The website always
uses the newest `ForecastRun`.

**Changing the database structure:** edit `models.py`, then
`python manage.py makemigrations market` and `python manage.py migrate`. Commit the new file in
`market/migrations/`.

---

## 6. The data pipeline and adding new CSV data

```
AgMarknet exports (district-level CSVs in data/raw/)
      |  scripts/clean_data.py
      v
data/clean/tn_district_clean.csv   (commodity, district, month, arrival_qty_mt, modal_price_rs_per_quintal, avg_growth_days)
      |  python manage.py import_market_data           (also loads sowing windows + soils for new crops)
      v
MarketRecord rows in PostgreSQL
      |  python manage.py run_forecasts
      v
ForecastRun + Forecast + Recommendation rows (per district + Tamil Nadu-wide)  --> shown on the website
      |  python manage.py send_alerts
      v
SMS to registered farmers (for their district and soil)
```

### 6.1 Which AgMarknet report to export

The cleaner expects the **"All Type of Report (All Grades)"** monthly export **with a District column**. The file
has a title row, then a header row:
`State/UT, District, Commodity Group, Commodity, Month, MSP, Arrival Quantity..., Arrival Unit, Min Price..., Modal Price..., Max Price..., Price Unit`,
with months like `January-2021`, and a few footer `Note:` lines. You can export one commodity group at a time
(Cereals, Pulses, ...). Put every export in `data/raw/`; the cleaner reads all `*.csv` files there and merges them.
The old state-level layout (no District column) is no longer accepted.

### 6.2 Adding new data (the normal monthly routine)

1. Export the new AgMarknet report(s) and save them in `data/raw/`, for example
   `data/raw/agmarknet_tn_cereals_districts_2027-01-10.csv`. Keep the older files too (or replace them with a
   full-range export). Identical copies are harmless: duplicates are removed.
2. With the venv active:

```bash
python scripts/clean_data.py                  # reads every CSV in data/raw/, writes data/clean/tn_district_clean.csv
python manage.py import_market_data           # adds new months, updates existing ones, never duplicates
python manage.py run_forecasts                # builds a new forecast run
python manage.py send_alerts --dry-run        # preview the SMS texts
```

**What `clean_data.py` does for you, and reports at the end** (every removed row is listed in
`data/clean/dropped_rows.csv` so nothing disappears silently):

- removes the footer notes and any non-Tamil Nadu rows;
- renames districts to the canonical spellings (an unrecognised district stops the script and tells you what to add
  to `ALIASES` in `market/districts.py`);
- **drops the current, still-incomplete month.** An export taken on 10 December contains only 10 days of December,
  which would look like a crash in arrivals. Use `--keep-current-month` to keep it;
- drops rows with missing or zero price or arrivals, and duplicate crop+district+month rows;
- **drops isolated price glitches:** a month whose price is under half or over double the median of the months
  around it (for example one Ariyalur black gram month at Rs 2,020 between Rs 5,400 and Rs 5,659). The model then
  treats it as a gap;
- **keeps only commodities listed in `market/growth_data.py`.** Processed dals, beans, green peas and similar
  are skipped (and named in the report). Use `--strict` to stop instead.

### 6.3 Adding a CSV that is already in clean format

If you prepared the data yourself, skip `clean_data.py`. The file needs exactly these columns:

```csv
commodity,district,month,arrival_qty_mt,modal_price_rs_per_quintal,avg_growth_days
Ragi(Finger Millet),Salem,2026-11-01,120.50,3350.00,110
```

`month` must be the first day of the month; `district` any known spelling (it is normalised). Then
`python manage.py import_market_data path/to/file.csv` and `python manage.py run_forecasts`.

### 6.4 Adding or fixing a single row by hand

Open `/admin/`, go to **Market records**, and add or edit a row. Then run `run_forecasts`.

### 6.5 Adding a new crop

1. Add a line to `CROP_INFO` in `market/growth_data.py` (key = the AgMarknet **Commodity** text exactly):
   ```python
   "Wheat": (120, "Wheat", "கோதுமை"),     # (days to harvest, English name, Tamil name)
   ```
2. Add its sowing windows and soils to `PROFILES` in `market/crop_profiles.py`:
   ```python
   "Wheat": {"seasons": [("Rabi", 11, 12)], "best": ["alluvial"], "suitable": ["black", "clay"]},
   ```
   (A crop with no profile may be sown in any month and fits any soil.)
3. Run the pipeline in 6.2. Have a native speaker check any Tamil names.

### 6.6 Sowing windows and soils: where they live and how to change them

- The starting values are in `market/crop_profiles.py`. **They are approximate figures from general Tamil Nadu
  agronomy knowledge, not copied from a dataset. Check each crop against the TNAU Crop Production Guide
  (agritech.tnau.ac.in) before you show them to farmers.** The same goes for `avg_growth_days`.
- `import_market_data` loads them into the `CropSeason` and `CropSoil` tables for crops that have none yet; crops
  that already have rows are left alone, so edits made in `/admin/` are never overwritten by a re-import.
- To edit one crop: `/admin/` -> Crops -> open the crop -> change the inline Crop seasons / Crop soils tables.
- To reload everything from the file (discarding admin edits): `python manage.py seed_crop_profiles --overwrite`.
- Season names follow local usage (Kuruvai, Samba, Thaladi, Navarai, Aadi and Purattasi pattam, Rabi, Summer).

### 6.7 Wiping the database and starting fresh

```bash
python manage.py reset_market_data              # shows what will be deleted, asks you to type 'delete'
python manage.py reset_market_data --yes        # no question asked
python manage.py reset_market_data --include-farmers    # also deletes registered farmers
```

It deletes market records, forecasts, recommendations, forecast runs, sowing windows, soils, crops and SMS logs.
**Farmer registrations are kept** unless you add `--include-farmers` (farmers' "crops of interest" choices are
cleared along with the crops). Then reload: `import_market_data` -> `run_forecasts`. This does not change the
database structure; for that use `migrate`.

### 6.8 Why a series is skipped, and how to change it

`run_forecasts` forecasts each crop **per district** and also **Tamil Nadu-wide** (all districts combined: arrivals
added, price averaged weighted by arrivals). A series is skipped when:

- it has **fewer than 36 usable months** in an unbroken stretch (`--min-obs`). Gaps of up to 2 missing months are
  filled by straight-line interpolation (`--max-gap`); a longer gap restarts the stretch;
- or its latest month is **more than 3 months older** than the newest month in the whole database
  (`--max-stale-months`), for example a variety that stopped being reported.

The skip reasons are printed (Tamil Nadu-wide ones individually, district ones as a count) and stored in
`ForecastRun.skipped` (visible in `/admin/`).

What the data you loaded on 10 Dec 2026 supports (data through Nov 2026):

| Setting | Tamil Nadu-wide crops forecast | District series |
|---|---|---|
| default (`--min-obs 36 --max-gap 2`) | Bajra, Maize, Paddy (Common), Ragi | 22 (Maize 9, Paddy 9, Ragi 4) |
| `--max-gap 8` | + Jowar, Red gram | 37 |
| `--min-obs 24 --max-gap 8` | the same 6 | 66 |

Loosening the thresholds gives more forecasts, but forecasts built on interpolated gaps or short history are less
reliable. The home page shows each forecast's "past test miss" so you can see it.

```bash
python manage.py run_forecasts --max-gap 8
python manage.py run_forecasts --workers 4      # fit models in 4 processes (default: your CPU count, max 6)
```

All options: `--horizon` (12), `--min-obs` (36), `--max-stale-months` (3), `--max-gap` (2), `--min-gain-pct` (5.0),
`--sow-lookahead` (3), `--workers`, `--district-arrivals`.

### 6.9 Checking that the import worked

```bash
python manage.py shell
>>> from market.models import MarketRecord
>>> MarketRecord.objects.count()
>>> MarketRecord.objects.filter(district="Salem").order_by("-month").first()
```

Or look at **Market records** in `/admin/` (filter by crop and district). The picks table on the home page shows
"data through <month>" from the newest forecast run.

## 7. The forecasting engine

Code: `market/forecasting.py`. It has no Django imports, so `scripts/forecast_arima.py` can run it straight from the
clean CSV with no database (`python scripts/forecast_arima.py`; it writes `data/clean/forecasts.csv` and
`recommendations.csv`).

**Which series are forecast** (`forecast_all`): for every crop, one **Tamil Nadu-wide** series (`aggregate_state`:
arrivals summed, price averaged weighted by arrivals) and one series per **district**. Price is forecast for every
series; arrivals only for Tamil Nadu-wide (add `--district-arrivals` for all). The statewide arrival forecast is
used as a supply signal in recommendations when available; district arrivals are not used for advice.
Series that are too short or too old are skipped (section 6.8). If the set of reporting districts changes over time,
the Tamil Nadu-wide series can shift a little.

For each series and metric:

1. **`to_monthly`** builds a regular month-by-month series. Short gaps are interpolated; if a longer gap remains,
   only the most recent unbroken stretch is kept.
2. **`_choose_d`** picks the differencing order *d* (0, 1 or 2) with the Augmented Dickey-Fuller test, differencing
   while the series still looks like it drifts (p-value above 0.05).
3. **`fit_best_arima`** fits all 16 combinations of *p* and *q* from 0 to 3 and keeps the lowest **AIC** (rewards fit,
   penalises complexity). A constant term is included only when *d* is 0.
4. **`forecast_series`** forecasts `horizon + stale` months ahead with an **80% interval** (`alpha=0.2`), clipped at
   zero. (`stale` covers a series whose last data is a month or two older than the dataset end.)
5. **`backtest_mape`** hides the last 6 months, refits on the earlier data and reports the **MAPE** (average
   percentage miss) on those 6 months. It returns nothing for series shorter than 30 months. This is the "past test
   miss" on the website.

Fitting is the slow part (about 30 series took 30 seconds on one CPU core). `run_forecasts` fits series in parallel
worker processes (`--workers`); results are identical to a single process.

**Not modelled:** yearly seasonality (plain ARIMA, not SARIMA), weather, policy changes, or the effect of many farmers
planting the same crop. `SARIMAX` with `seasonal_order=(P, D, Q, 12)` in `fit_best_arima` is the natural next step.

---

## 8. Recommendations

Code: `build_recommendations()` in `market/forecasting.py`. For every crop and every area (each district that has a
forecast, plus Tamil Nadu-wide), using the price forecast:

```
candidate sow months = the next 3 months, starting 2 months after the last month of data
                       (the month after the last data month is "now"), keeping only months inside
                       one of the crop's sowing windows (CropSeason)
harvest month        = sow month + ceil(avg_growth_days / 30)
expected price       = forecast modal price in the harvest month
80% interval         = forecast lower/upper bounds at harvest, stored as price_low / price_high
baseline             = average actual modal price in the same calendar month over recent years
                       (last 3 occurrences with at least 2 values; else last 12-month average)
gain %               = (expected price / baseline - 1) x 100
arrivals signal      = statewide forecast arrivals at harvest vs recent average, as % change
```

The **best candidate sow month** is kept for each crop. The crop is recommended only if that gain is at least
`--min-gain-pct` (default 5). `--sow-lookahead` (default 3) sets how many months ahead to look. A crop with no
sowing windows may be sown in any month. Because of the sowing windows, picks change through the year: in
December only winter and summer crops can appear; paddy's Kuruvai and Samba windows reappear in June to September.

All crops that pass are stored, ranked by gain within their area. Showing only the top few is done when the picks
are displayed (5 on the website, 3 in an SMS; see `market/picks.py`). The home page shows each pick's 80% harvest
range, arrivals signal, backtest MAPE where available, and how many districts have their own forecasts.

**Soil:** when a visitor or farmer has a soil type, `picks.py` drops crops that grow *poorly* on it (no `best` or
`suitable` row) and labels the rest "Best" or "Suitable". "Not sure" or a crop with no soil data keeps everything.

**District fallback:** `picks.area_for()` uses the farmer's or visitor's district if that district has forecasts,
otherwise the Tamil Nadu-wide recommendations (and the page says so). A district can have its own forecasts yet no
recommendation if no crop clears the threshold; in that case nothing is texted and the page says "No crop stands out".

Worked example: ragi, 110 days -> `ceil(110/30) = 4` months. Data ends in October, so sowing can start in December,
which is inside ragi's irrigated Margazhi-Thai window (December to February). Harvest is April. If the April
forecast is 3,300 and the usual April price over recent years is 3,000, gain is +10% and ragi is recommended.

**Model accuracy / drift note:** each pick shows the backtest MAPE (average miss on the last 6 known months)
when the series is long enough. `how_it_works.html` explains that forecasts are estimates and can miss for
weather, pests or policy reasons. The benchmark is a same-month seasonal baseline, not a seasonal ARIMA; a crop's
"past test miss" can still be larger than its gain (for example maize +6% with a typical miss near 20%). Treat
small gains and arrival swings as uncertain, and re-check after each monthly run.

The arrival (tonnage) forecast is used as a supply signal (higher arrivals often soften prices) when a statewide
arrival forecast exists for that crop; it does not change the gain threshold.

---

## 9. Pages, views and URLs

| URL | View (`market/views.py`) | Template (`market/templates/market/`) |
|---|---|---|
| `/` | `HomeView` | `home.html` |
| `/how-it-works/` | `HowItWorksView` | `how_it_works.html` |
| `/register/` | `RegisterView` | `register.html` — validates details, texts a 6-digit code, saves the farmer only after verification |
| `/register/verify/<pk>/` | `verify_register_otp` | `otp_verify.html` — enter or resend the registration code |
| `/registered/` | `RegisteredView` | `registered.html` |
| `/account/` | `DataRequestView` | `data_request.html` — public self-service: stop SMS, request account deletion (erased after 14 days) or cancel a pending deletion; phone + action + confirmation, then SMS OTP verification |
| `/account/verify/<pk>/` | `verify_account_otp` | `otp_verify.html` — confirm the code before the stop/delete/recover action runs; unknown numbers see the same page but get no SMS |
| `/account/recover/<token>/` | `recover_account` | `recover_account.html` — one-click recovery link for a pending deletion within its 14-day window |
| `/account/edit/` | `EditStartView` | `edit_start.html` — start self-service profile editing with phone number + SMS OTP |
| `/account/edit/verify/<pk>/` | `verify_edit_otp` | `otp_verify.html` — confirm the edit code (opens a 15-minute edit session) |
| `/account/edit/form/` | `EditProfileView` | `edit_profile.html` — edit name, language, district, village, land, soil, water source, crops and SMS choice |
| `/verify/resend/<pk>/` | `resend_otp` | POST-only; invalidates the old code and sends a new one for any of the three OTP purposes |
| `/terms/` | `TermsView` | `terms.html` |
| `/credits/` | `CreditsView` | `credits.html` (standalone, no site header or footer) |
| `/assistant/` | `AssistantView` | `assistant.html` — rule-based helper (GET `?q=` works without JS; POST also answers the chat widget as JSON) |
| `/tasks/purge-expired-data/`, `/tasks/run-forecasts/`, `/tasks/send-alerts/`, `/tasks/monthly/` | task views in `views.py` | POST-only, `Authorization: Bearer <CRON_SECRET>`; JSON `{"ok", "output"}`; failures return 500 and call `ALERT_WEBHOOK_URL` if set |
| `/sms/status/`, `/sms/inbound/` | `twilio_status`, `twilio_inbound` | POST-only Twilio webhooks, `X-Twilio-Signature` validated against `TWILIO_AUTH_TOKEN`; status updates `SMSLog`, inbound STOP sets `sms_consent=False` |
| `/staff/login/` | `staff.sign_in` | `staff.html` (staff page `login`) — email + password + authenticator code, any browser; IP rate-limited |
| `/staff/forgot/` | `staff.forgot_password` | `staff.html` (`forgot`) — self-service password reset with email + current authenticator code + new password |
| `/staff/join/` | `staff.join` | `staff.html` (`join`) — create an admin account with a single-use invite code |
| `/staff/` | `staff.home` | `staff.html` (`home`) — online dashboard: latest forecast run, forecastable crops, pending batches, and (Owners) farmer and SMS totals; 30 idle-minute session |
| `/staff/data/` | `staff.data` | `staff.html` (`data`) — upload an AgMarknet CSV (cleaned by `scripts/clean_data.py`) or enter one manual row, then preview |
| `/staff/data/<pk>/` | `staff.review` | `staff.html` (`review`) — approve or reject a pending batch; any signed-in admin may decide |
| `/staff/messages/` | `staff.messages` | `staff.html` (`messages`) — Owners only: SMS history inside the 50-day window, newest first, filter by delivery status and district, paginated 25 per page; phone numbers are masked (`+91 ••••• 3210`) and names are not shown |
| `/staff/admins/` | `staff.admins` | `staff.html` (`admins`) — Owners only: invite, list and remove admins |
| `/staff/farmers/` | `staff.farmers` | `staff.html` (`farmers`) — Owners only: stop SMS or delete all data for a verified farmer request |
| `/admin/` | Django admin | - (Owners only, behind the staff sign-in; `/admin/login/` redirects to `/staff/login/`) |

Shared templates: `base.html` (header, nav, footer; all pages extend it),
`_field.html` (one form field), `_terms_body.html` (the terms text, shared by `/terms/` and step 3
of registration), `_forecast_chart.html` (the illustrative chart, with made-up numbers, used on
the home and how-it-works pages).

**What the home page reads from the database** (`HomeView.get_context_data` and `picks.picks_for`): the newest
`ForecastRun`; the recommendations for the chosen **district** and **soil** (query string `?district=Vellore&soil=red`,
which works without JavaScript; the selects submit automatically when JavaScript is on); each pick's backtest MAPE
and soil fit; and all crops flagged `is_forecastable`, with their sowing months and best soils. Everything else on the page (hero copy, the principle line, the steps) is static
text in `home.html`; the hero panel and the market updates list reuse the same `run` and `picks`.

**Rule-based assistant** (`market/chatbot.py`, `AssistantView`, `assistant.html`, the chat widget in
`base.html`, and the assistant block in `app.js`): there is no AI service and no conversation storage. `answer()`
lower-cases the question, checks it against ordered keyword/pattern rules (greeting, privacy/unsubscribe, contact,
crop facts, district/soil picks, covered crops, then short registration help for every step and field — phone,
name, language, district, village, land, soil, water, crops, terms, after-register and account edits — then
help/menu, registration overview and how-it-works) and falls back to a polite "did not understand" message.
Answers are kept short (a few lines, with bullets where useful). Questions in Tamil script are answered in Tamil
from the `MESSAGES` table (each intent has `en` and `ta` text; Tamil suggestions are offered too), and English
keywords still work. Crop picks are read live from the latest `ForecastRun` through `picks.picks_for()`, so they
always match the home page. District aliases come from `districts.ALIASES`; soil words are mapped in
`chatbot.SOIL_WORDS`. Replies never include names or phone numbers and never expose `/staff/` or `/admin/` links.
Questions longer than 500 characters are rejected. Nothing is written to the database, which keeps the assistant
outside the 50-day message retention rules (there is nothing to retain or delete). The chat widget is not shown on
`/staff/` pages; the assistant page itself still works with JavaScript off.

**Adding a page:** (1) add a view class in `views.py`, (2) add a `path(...)` line in `urls.py`,
(3) create the template with `{% extends "market/base.html" %}` and fill `{% block content %}`,
(4) add a link in `base.html`.

**Editing text:** it is all plain HTML in the templates. The home hero is the `.hero` section in
`home.html`; the ARIMA explanation lives in `how_it_works.html`. The footer has navigation and legal
links only; no public phone number or email is listed yet. Team and mentor details live in `credits.html`.

---

## 10. The 3-step registration

**Files:** `market/forms.py` (fields, validation, step grouping), `views.py` (`RegisterView`),
`register.html` (markup), `app.js` (the stepper), `style.css` (the `.wizard`, `.progress`, `.step`
rules).

**How it works**

- It is *one* HTML form and *one* POST. The page shows three panels (`<section class="step">`) one
  at a time. `FarmerRegistrationForm.STEPS` lists which fields belong to which step. The template
  loops over `form.step_blocks()`.
- **Browser side** (`app.js`, "registration stepper"): **Next** checks the visible fields with the
  browser's built-in validation (`required`, number, phone pattern) and only then moves on.
  Step 3 shows a summary of what the farmer entered. Pressing Enter moves to the next step instead
  of submitting early. If JavaScript is off, all three steps are shown on one page and the form
  still submits normally.
- **Server side** (`forms.py`): the server re-checks everything, because browser checks can be
  bypassed. It normalises the phone number (`98765 43210`, `09876543210`, `+919876543210` all
  become `+919876543210`), restricts district to the 38 Tamil Nadu districts, requires land area
  above zero, and requires both tick boxes.
- If the server finds a problem (for example invalid details), the page is shown again and `RegisterView`
  sets `start_step` to the **first step containing an error**, so the farmer lands where the problem is.
- On a valid POST the cleaned data is held in the session and a 6-digit code is texted to the number
  (`otp.issue`). **No `Farmer` row is created or changed yet.** The farmer enters the code at
  `/register/verify/<pk>/`; a wrong or expired code changes nothing. After a correct code the farmer is created,
  or the existing farmer with that number is updated, and `terms_accepted_at`/`terms_version` are stored.
  Resending issues a new code and invalidates the old one. OTP codes are stored only as HMAC hashes
  (`PhoneVerification`), expire after 10 minutes, allow 5 attempts and can be used once. Public registration and
  OTP screens are rate-limited per IP (`RATE_LIMITS["register"]`).

**Terms text**

- Edit `market/templates/market/_terms_body.html`. It appears in step 3 and at `/terms/`.
- After a **material change**, bump `TERMS_VERSION` in `market/models.py` (for example
  `"2027-03-v2"`). New registrations then record the new version. Existing farmers keep the
  version they accepted. Making existing farmers re-accept is not built yet.
- The text is a plain-language **draft**. Have a qualified person review it before launch.

**Adding a field** (example: a "mobile type" question)

1. Add the field to `Farmer` in `models.py`; run `makemigrations` and `migrate`.
2. Add its name to `Meta.fields` in `forms.py` and to the right group in `STEPS`.
3. Show it: fields in `STEPS` render automatically through `_field.html`. Special widgets (like
   the crop check-boxes) are handled in `register.html`.
4. Optionally add it to the step-3 summary (`fillReview` in `app.js`) and to `FarmerAdmin` in
   `admin.py`.

---

## 11. SMS alerts

Code: `market/sms.py` (text and Twilio call) and `market/management/commands/send_alerts.py`.

```bash
python manage.py send_alerts --dry-run     # prints each message, sends nothing
python manage.py send_alerts               # really sends (needs Twilio keys in .env)
```

- Who gets a message: farmers with `is_active` and `sms_consent` set, who have not already been
  sent a message for the **latest run**. Each farmer gets picks for **their own district** (or Tamil Nadu-wide if
  their district has no forecast), filtered to crops that suit **their soil** and, if they chose any, to **their crops
  of interest**. The message names the area, e.g. "NilamTech (Vellore): Plant Paddy ...". The `SMSLog` unique constraint (farmer + run) also
  guarantees one message per farmer per run, so running the command twice is safe. Failed sends are
  retried on the next run.
- What they get: the top recommendation in their language, plus up to two "also good" crops. If nothing matches
  their district, soil and crops, they are skipped (the command prints how many).
  English text avoids the rupee sign so it stays in cheap GSM-7 encoding; Tamil is sent as UCS-2
  (more characters per segment cost).
- To change wording, edit `build_message()` in `sms.py`. Have the Tamil reviewed by a native
  speaker. Every message ends with `" Reply STOP to stop SMS."`; `send_sms()` also passes
  `TWILIO_STATUS_CALLBACK_URL` as the status callback when configured.
- **Delivery status and STOP replies:** `/sms/status/` (Twilio status callback) updates `SMSLog.status`/`error`
  from `MessageSid`; `/sms/inbound/` treats STOP/STOPALL/UNSUBSCRIBE/CANCEL/END/QUIT (and Tamil equivalents if
  configured by Twilio) as a request to set `sms_consent = False`. Both are POST-only, validate the Twilio
  signature (`X-Twilio-Signature`) with `TWILIO_AUTH_TOKEN` (`sms.valid_twilio_request`), and are closed (403)
  when no token is set. They are rate-limited per IP.
- **Scheduling:** use the included `render.yaml` (Render Cron Jobs call the commands directly) or any external
  scheduler. The HTTP task endpoints are POST-only with `Authorization: Bearer <CRON_SECRET>`:
  `/tasks/purge-expired-data/`, `/tasks/run-forecasts/`, `/tasks/send-alerts/`, and `/tasks/monthly/`
  (`run_forecasts` then `send_alerts`). When `CRON_SECRET` is empty they return 404; failures return 500 and
  `ALERT_WEBHOOK_URL` receives a JSON body with `task`/`error` plus `text` (Slack) and `content` (Discord)
  copies (best-effort, no farmer data). The management commands call the same alert helper on failure, and
  `send_alerts` also alerts when any SMS send fails, so direct Render Cron Job runs without an HTTP endpoint
  still report failures when `ALERT_WEBHOOK_URL` is set.
- **Unsubscribe / deletion:** farmers can use `/account/` themselves: **Stop SMS** turns off `sms_consent` and
  keeps the account; **Delete my account and all data** stops SMS immediately, schedules erasure **14 days**
  later (`ACCOUNT_DELETION_GRACE_DAYS`) and gives a recovery link (plus a "Cancel a pending deletion" option on
  the same form) valid until then. Each action requires a 6-digit SMS code sent to the registered number before
  it runs. Unknown numbers get the same verification page but no SMS is sent, so registration status is not
  revealed. When the 14 days end, `purge_expired_data` removes the farmer, crop choices and SMS logs and leaves
  a no-PII `DeletionRecord` (reason `self-service`). An Owner can also handle a request immediately at
  `/staff/farmers/`. A farmer can be deactivated in `/admin/` (deleting in Django admin is disabled on purpose).
  See section 15 and [docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md).
- **Retention:** message records (`SMSLog`) are kept for **50 days** after sending (`SMS_RETENTION_DAYS` in
  `nilamtech/settings.py`), and pending self-service deletions are carried out **14 days** after the request
  (`ACCOUNT_DELETION_GRACE_DAYS`), by the daily `python manage.py purge_expired_data` command. It also removes
  expired phone-verification codes and rate-limit buckets older than a day. Twilio's own logs and hosting backups
  are separate copies; see [docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md) for handling them. Schedule the
  purge daily alongside the monthly pipeline.

---

## 12. Front end

All in `market/static/market/`: `style.css`, `app.js`, and `img/`. There is no build step, no
jQuery and no framework. Save the file and refresh the browser (hard refresh with Ctrl+Shift+R if
you still see the old look).

### 12.1 How the look maps to the page layout

The look is a field notebook: warm paper surfaces, ink-green rules, serif headings (Newsreader), flat
bordered blocks and no gradients or drop shadows. Sections are separated by whitespace and rules rather
than boxed card grids.

| Section (top to bottom) | Template | Main CSS classes |
|---|---|---|
| Header: logo, display options (dark, high contrast, text size) | `base.html` | `.top-header`, `.brand`, `.a11y`, `.tool-btn`, `.textsize` |
| Navigation with dropdown | `base.html` | `.navsection`, `.menu`, `.sub`, `.nav-cta` |
| Static editorial hero + latest-forecast panel | `home.html` | `.hero`, `.hero__grid`, `.hero__panel`, `.hero__pick` |
| Principle pull-quote | `home.html` | `.principle`, `.principle__inner` |
| Picks table + static Market updates list | `home.html` | `.picks`, `.updates` |
| Crops index (text only, no photos) | `home.html` | `.crop-index`, `.crop-entry` |
| How-it-works teaser + chart | `home.html` | `.teaser`, `.steps`, `.chart` |
| Footer | `base.html` | `.footer-section` |

### 12.2 Colours and design tokens

At the top of `style.css`, the `:root { ... }` block holds the palette and fonts. Change a value
there and it changes everywhere:

```css
--navy: #1c3a2c;   --green: #2b5d40;   --saffron: #a8581f;   /* deep green + terracotta accent */
--ink: #252820;    --muted: #5b6152;   --line: #d6ceb9;   --light: #f0eadb;   --white: #fbf8f0;
--heading: #1b3527;   --link: #235b40;   --positive: #1f6a3c;   --danger: #a3281c;
--shadow: none;                                               /* flat design: borders, not shadows */
--nav-h: 52px;                                                /* height of the nav bar */
--radius: 3px;                                                /* shared corner radius */
```

The extra tokens (`--heading`, `--link`, `--white`, `--light`, `--line`, `--field-bg`, `--field-border`,
`--callout-*`, `--badge-*`, `--pill-*`, `--checked-bg`, etc.) exist so the display options at the end of `style.css`
can re-theme the whole site: `html[data-theme="dark"]` and
`html[data-contrast="high"]` each redefine the tokens (plus a few structural rules). `--navy`/`--navy-dark` are
for dark bar backgrounds and stay dark in every theme; text colours use `--heading`/`--ink`. When adding a rule,
use the tokens rather than a literal `#fff` or `#0b2c6f`, or dark mode will miss it. Priority when modes are
combined: high contrast wins over dark.

### 12.3 Changing the fonts

Fonts are set in **two places**.

1. **`base.html`** loads them from Google Fonts (the `<link rel="stylesheet" href="https://fonts.googleapis.com/css2?...">` line).
2. **`style.css`** names them in two variables:

```css
--font-head: "Newsreader", "Noto Sans Tamil", Georgia, serif;          /* headings */
--font-body: "Inter", "Noto Sans Tamil", system-ui, sans-serif;       /* paragraphs, nav, buttons */
```

**Steps to switch (example: Mukta for body, Merriweather for headings)**

1. Go to <https://fonts.google.com>, pick a font, choose the weights you need, and copy the
   `<link>` it gives you.
2. In `base.html`, replace the Google Fonts `<link rel="stylesheet" ...>` line with the new one.
   Keep the `Noto+Sans+Tamil` family in it so Tamil text still renders.
3. In `style.css`, change the variables:

```css
--font-head: "Merriweather", "Noto Sans Tamil", Georgia, serif;
--font-body: "Mukta", "Noto Sans Tamil", system-ui, sans-serif;
```

(Replace "Newsreader"/"Inter" in the Google Fonts `<link>` and in `style.css` together.)

4. Refresh. Keep the Tamil font in the list: a font that lacks Tamil glyphs falls through to the
   next one, so Tamil still displays.

**Self-hosting fonts (recommended for production):** it avoids a request to Google (faster on slow
rural networks, and no third party sees your visitors). Download the `.woff2` files, put them in
`market/static/market/fonts/`, remove the Google `<link>` from `base.html`, and add to the top of
`style.css`:

```css
@font-face {
  font-family: "Inter";
  src: url("fonts/Inter-Medium.woff2") format("woff2");
  font-weight: 500;
  font-display: swap;
}
```

Repeat for each family and weight you use. The text-size buttons (A- A A+) scale everything because
sizes are in `rem`, so keep using `rem` (not `px`) for text.

### 12.4 JavaScript (`app.js`)

One self-contained function, in clearly labelled blocks:

| Block | What it does | Things you can tweak |
|---|---|---|
| display preferences | Dark mode and High contrast buttons; saves `nt-theme`/`nt-contrast` in `localStorage`; keeps `aria-pressed` in sync; follows OS dark/higher-contrast changes until the visitor picks a side | - |
| text size | A- / A / A+ buttons; remembers the choice | step size and limits (`+ 8`, `87`, `130`) |
| sticky nav + mobile menu | darker bottom rule on scroll; Menu button on phones | - |
| scroll-in | adds the class `is-in` when an element scrolls into view | threshold `.3` (30% visible) |
| tabs | the AR / I / MA explainer; arrow keys work | - |
| assistant widget | opens/closes the chat panel (Escape closes), sends questions to `/assistant/` with `fetch`, renders the reply, links and follow-up chips; never stores the conversation | - |
| registration stepper | section 10 | - |

The saved display and text-size preferences are applied by a tiny inline script in `base.html` **before**
the page paints, so there is no light/dark flash or text-size jump on load. There are no auto-playing
marquees, tickers or carousels anymore; the only motion is hover/focus feedback, the tabs, the chart draw
and the stepper.

### 12.5 Animations

**What already exists**

| Effect | Where | How it is done |
|---|---|---|
| Dropdown fade/slide; underline growing under nav items | `.sub`, `.menu > li > a::after` | CSS transitions |
| Bars fill, chart line draws itself | `.bar i`, `.chart .hist` | CSS triggered by the `is-in` class |
| ARIMA tab panels fade in, diagram lines draw | `.tabs__panel`, `.tabs__panel [data-anim]` | CSS keyframes; JS replays on tab change |
| Stepper slide-in, progress line fills, tick draws | `.step`, `.progress`, `.done__tick` | CSS |
| Section headings fade up | `.reveal` | CSS + the scroll-in block |
| Every animation stops for visitors who set "reduce motion" in their OS | end of `style.css` | `@media (prefers-reduced-motion: reduce)` |

**Add more - the three easy recipes**

1. **Hover effect (CSS only).** Add the ready-made class `lift` to any bordered block:
   `<div class="card lift">` gives it an accent border on hover. Or write your own:

   ```css
   .mything { transition: border-color .2s, background .2s; }
   .mything:hover { border-color: var(--saffron); background: var(--light); }
   ```

2. **Fade/slide in when scrolled into view.** Add the class `reveal` to any element. Variants:
   `reveal--left` (slides from the left) and `reveal--zoom` (grows slightly). Stagger a row of
   items with a delay:

   ```html
   <div class="card reveal" style="--d:0s">...</div>
   <div class="card reveal" style="--d:.1s">...</div>
   <div class="card reveal reveal--zoom" style="--d:.2s">...</div>
   ```

   Do not put `reveal` on elements that already have their own `transition` or hover effect;
   it would override their transition timing. Wrap them in a `<div class="reveal">` instead.

3. **A new keyframe animation.**

   ```css
   @keyframes wiggle { 0%,100% { transform: rotate(0) } 25% { transform: rotate(-4deg) } 75% { transform: rotate(4deg) } }
   .nav-cta:hover { animation: wiggle .5s; }
   ```

**Count-up numbers (example).** Add `<span class="count" data-to="38">0</span>` and, inside `app.js`
next to the scroll-in block:

```js
$$(".count").forEach(function (el) {
  var to = +el.dataset.to, t0 = null;
  new IntersectionObserver(function (es, o) {
    if (!es[0].isIntersecting) return; o.disconnect();
    requestAnimationFrame(function step(t) {
      t0 = t0 || t; var k = Math.min((t - t0) / 1200, 1);
      el.textContent = Math.round(to * k); if (k < 1) requestAnimationFrame(step);
    });
  }).observe(el);
});
```

**Rules of thumb:** animate only `transform` and `opacity` (smooth on cheap phones); keep durations
between .2s and .8s; never autoplay anything that matters without a pause control; test with
"reduce motion" switched on.

**Slow phones / data:** the site currently ships no raster images or hero SVGs, so the only network
requests are the CSS, JS and Google Fonts. If you add photos later, compress them (for example WebP,
about 150-250 KB, 1200-1600 px wide).

### 12.6 Images

The pages are text-and-rule only right now (the logo is an inline SVG in `base.html` and the forecast
chart is inline SVG). The old hero and crop placeholder SVGs were removed. To add real photos later,
put them in `market/static/market/img/` and reference them with `{% static %}`. For per-crop photos,
add an `image` field to `Crop` or a lookup by crop name in the template. Always give meaningful `alt`
text for photos that carry information; leave `alt=""` for decoration.

### 12.7 Responsive behaviour

Breakpoints at the bottom of `style.css`: 1020 px (hero, picks sidebar, teaser and explainer stack),
820 px (nav becomes a Menu button, dropdowns become an indented list), 640 px (single-column forms
and crop index, stacked footer). Test with the browser's device toolbar (F12, then the phone
icon).

### 12.8 Accessibility already included

- Skip link to `#main-content`; landmark elements (`header`, `nav`, `main`, `footer`, labelled `section`s).
- Keyboard-operable menu, tabs, stepper, chat widget and display buttons; visible focus rings
  (`:focus-visible`); `aria-pressed` on the display toggles; `aria-expanded`/`aria-controls` on the menu and
  chat launcher; `aria-live` on the chat log.
- Labelled form controls and error summaries; `lang="ta"` on Tamil text (brand tagline and Tamil crop names) so
  screen readers switch voice.
- Display options in the header: **text size** A-/A/A+, **dark mode** and **high contrast** (black/white palette,
  underlined links, stronger borders and focus rings). Preferences persist per device. With nothing saved,
  `prefers-color-scheme: dark` and `prefers-contrast: more` are honoured.
- `@media (prefers-reduced-motion: reduce)` stops every animation.
- Colour contrast: body text, muted text, links, buttons and status pills use the token pairs above; high-contrast
  mode goes to pure black on white. Keep these when you change things, and check both themes after CSS edits.

---

## 13. Admin accounts, staff area and the Django admin

There is no public admin sign-up. **The single source of truth for accounts, data storage and deletion is
[docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md).** In short:

1. **First Owner:** run `python manage.py create_first_admin` on the server once (email, password, authenticator
   setup key). `--recover` resets a locked-out Owner from the server.
2. **Invites:** an Owner opens `/staff/admins/` and invites an email as **Owner** (everything) or **Data admin**
   (crop data only). The code is shown once, works once, is bound to that email and expires in 48 hours.
3. **Join and sign in:** the invitee opens `/staff/join/` (the page shows an authenticator setup key), then signs in
   at `/staff/login/` with email + password + current 6-digit code from **any computer or phone browser**. Five
   wrong tries lock the account for 15 minutes; sign-in is also rate-limited per IP. TOTP now uses `pyotp`
   (`totp_step` / `new_secret`, 32-character base32 secrets). A signed-in admin who forgets their password can
   reset it at `/staff/forgot/` with email + current authenticator code + new password (the used time-step cannot
   be replayed); `create_first_admin --recover` remains the server-side fallback. Sessions end after **30 idle
   minutes** (`SESSION_COOKIE_AGE` + `SESSION_SAVE_EVERY_REQUEST`).
4. **Removing an admin:** Owner at `/staff/admins/` (confirmation required; self-removal and removing the last
   Owner are blocked). The account is disabled and anonymised, the staff profile is deleted and a no-PII
   `DeletionRecord` is written.
5. **Farmer requests:** farmers can stop SMS, request deletion, recover or edit details themselves at
   `/account/` and `/account/edit/`, always confirming a 6-digit SMS code sent to the number first. A deletion
   request stops SMS immediately and erases the account after 14 days unless cancelled with the recovery link or
   the cancel option; when the purge runs it leaves a no-PII `DeletionRecord`. An Owner can also delete
   immediately at `/staff/farmers/` after verifying the request. Deleting a farmer in Django admin is disabled so
   every deletion goes through one of these pages and is recorded.
   **Online dashboard and message history:** `/staff/` is the dashboard after sign-in: latest forecast run, number
   of forecastable crops, pending crop-data batches, and for Owners also farmer counts and SMS totals/last send
   (empty database shows "Not run yet" and `0`s). Owners can open `/staff/messages/` for the last 50 days of SMS
   logs, filterable by status and district, 25 per page. The list shows the masked phone (`+91 ••••• 3210`), farmer
   number, district, language, status, error text and message body; full farmer details remain in `/admin/`.
6. **Crop data:** any signed-in admin at `/staff/data/` uploads an AgMarknet district-level CSV (max 4 MB, run
   through `scripts/clean_data.py`) or enters one manual row for edge cases. The cleaned rows become a
   `PendingBatch` and nothing enters the live crop tables until a signed-in admin reviews and approves it on
   `/staff/data/<pk>/`; reject leaves the database untouched. Both decisions record who decided and when. After
   approval run `python manage.py run_forecasts` to refresh forecasts, picks and SMS content.

**Django admin (`/admin/`)** is an Owner-only tool behind the same staff sign-in: `/admin/login/` redirects to
`/staff/login/`, and access requires a superuser account with an active MFA session (`request.session["mfa"]`
bound to that user). Legacy `createsuperuser` accounts have no `StaffProfile`/MFA step and are refused. Inside
`/admin/`:

- **Farmers**: search by name, phone or village; filter by language, district, soil, irrigation;
  tick/untick `is_active`. `terms_accepted_at` and `terms_version` are read-only. Deletion is disabled here on
  purpose; use `/account/` or `/staff/farmers/` so the deletion is recorded.
- **Market records**: view, add or edit prices by hand (prefer `/staff/data/` for uploaded data so cleaning and
  approval are recorded).
- **Forecast runs / Forecasts / Recommendations**: inspect any run, including which crops were
  skipped and why.
- **SMS logs**: delivery status and errors for each message (kept 50 days).
- **Crops**: edit display names, growth days, and (in the inline tables at the bottom of a crop) its **sowing
  seasons** and **soil suitability**. `is_forecastable` is reset on every forecast run.
- **Market records / Forecasts / Recommendations** can be filtered by district.
- **Pending batches / deletion records / invites** are visible read-only for audit in `market/admin.py`
  (invite hashes are excluded, and `StaffProfile`/TOTP secrets are not shown there; roles appear in the staff
  area instead).

**Production security settings** in `nilamtech/settings.py`: `DEBUG` defaults to `0` when unset (fail-closed;
`.env.example` sets `1` for local work), and with `DJANGO_DEBUG=0` the secret key is required, session/CSRF
cookies are HTTPS-only, HTTP redirects to HTTPS and HSTS is enabled, and `SECURE_PROXY_SSL_HEADER` trusts the
`X-Forwarded-Proto` header from a TLS-terminating proxy (Render/nginx) so the HTTPS redirect does not loop.
The database is read from `DATABASE_URL` when set (Neon on Render), otherwise from `POSTGRES_*`; non-local hosts
default to `sslmode=require` unless `POSTGRES_SSLMODE` or a `?sslmode=` query parameter overrides it. Hosts come
from `DJANGO_ALLOWED_HOSTS`; Render's `RENDER_EXTERNAL_URL` is added automatically. See `.env` setup and the
Render deployment section (17).

**Automated tests:** `.\.venv\Scripts\python.exe manage.py test market --settings=nilamtech.test_settings`
(SQLite in memory, no PostgreSQL needed).

---

## 14. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `psql not found` | PostgreSQL is not installed or not on PATH. Install it, restart the terminal, or create the user/DB by hand (section 1) |
| `password authentication failed for user "nilamtech"` | `POSTGRES_PASSWORD` in `.env` does not match the database user's password. Run `ALTER USER nilamtech PASSWORD '...'` or create a matching role/database |
| `relation "market_farmer" does not exist` / `no such table` | Migrations not applied: `python manage.py migrate` |
| `column market_farmer.village does not exist` | You updated the code but not the database: `python manage.py migrate` |
| `ModuleNotFoundError: No module named 'django'` | The venv is not active. Activate it (section 2) or use `.venv/bin/python` |
| `pip` says "externally-managed-environment" | Use a venv (Option A) |
| Home page says "The first forecast is not ready yet" | No forecast run exists: `import_market_data`, then `run_forecasts` |
| "No crop stands out right now" | A real result: no crop is forecast at least 5% above its average. Lower `--min-gain-pct` to test |
| `run_forecasts`: "skipped ... only N usable consecutive months" | Not enough history, or too many gaps (section 6.5) |
| `clean_data.py`: "Unexpected layout" | The CSV is not the AgMarknet "All Type of Report" layout (section 6.1) |
| `clean_data.py`: "No growth-days entry for ..." | Add the crop to `growth_data.py` (section 6.4) |
| Changed CSS/JS but nothing changes | Hard refresh (Ctrl+Shift+R). In production run `collectstatic` |
| Fonts look different | Google Fonts could not load (offline or blocked); the fallback font is used. Self-host (12.3) |
| "This number is already registered." | The phone number is unique per farmer. Update the old farmer record in `/admin/`, or remove it through `/account/` or `/staff/farmers/` (deletion is disabled in `/admin/` so it is recorded) |
| `DisallowedHost` / 400 error on Render | Add the domain to `DJANGO_ALLOWED_HOSTS` in Render's environment variables (Render's `RENDER_EXTERNAL_URL` is added automatically) |
| CSRF error on HTTPS | Add `https://nilamtech.onrender.com` (and any custom domain) to `DJANGO_CSRF_TRUSTED_ORIGINS` |
| Render build: `Set DJANGO_SECRET_KEY` | Add `DJANGO_SECRET_KEY` to the Render service's environment variables, then redeploy |
| Render: `no pg_hba.conf entry ... no encryption` or SSL required | `DATABASE_URL` is missing `sslmode=require`; use the Neon pooled URL with `?sslmode=require` |
| Render: redirect loop / site won't load over HTTPS | Check `DJANGO_DEBUG=0` and that Render sends `X-Forwarded-Proto: https`; `SECURE_PROXY_SSL_HEADER` is already set for production |
| Hosted cron returns 404 or 403 | Set `CRON_SECRET` in Render's env vars, redeploy, and POST to the URL with `Authorization: Bearer <CRON_SECRET>` (GET returns 405) |
| OTP SMS not arriving locally | Set `OTP_BACKEND=console` in `.env` and read the code from the server log (tests use `locmem` and `otp.OUTBOX`) |
| "Too many requests" on a form or sign-in | The database rate limiter in `settings.RATE_LIMITS` blocked the request; wait for the window to end or clear the bucket in `/admin/` / `purge_expired_data` |
| Twilio webhook returns 403 | `TWILIO_AUTH_TOKEN` is missing or the request signature does not match the URL Twilio called; check the callback URLs in `.env` and the Twilio console |
| Live site shows "The first forecast is not ready yet" | The Neon database has no forecast run yet (or `DATABASE_URL` points to a different/empty Neon database). Run `migrate`, `import_market_data`, `run_forecasts` with `DATABASE_URL` set to the Render/Neon DB |
| Live site `password authentication failed` or DB connection error | Render's `DATABASE_URL` is wrong/expired or has no `?sslmode=require`. Copy the current pooled connection string from Neon |
| `clean_data.py`: "Unrecognised district names" | Add the new spelling to `ALIASES` in `market/districts.py` |
| `clean_data.py`: "unexpected layout" | The export has no District column. Re-export the district-level report (section 6.1) |
| My district shows "Tamil Nadu-wide" picks | The district has too little market history for its own forecast (section 6.8). Not an error |
| "No crop stands out" for a district | A real result: no crop sown in the coming months is forecast 5%+ above its average there (or on that soil) |
| A crop I expect is missing from the picks | It is outside its sowing window this month (`CropSeason`), poorly suited to the chosen soil (`CropSoil`), or was skipped as too short/old (section 6.8) |
| Month missing at the end of the data | The incomplete current month is dropped on purpose (section 6.2) |
| `run_forecasts` seems slow | Use `--workers N`. Roughly 30 series take 30 seconds on one core |

---

## 15. Known limitations and to-do list

Be upfront about these in the demo.

1. **OTP delivery depends on Twilio.** Registration, self-service stop/delete/recover and profile edit need a
   working SMS sender (`OTP_BACKEND=twilio` in production). Local development prints codes to the log
   (`OTP_BACKEND=console`). A failed send leaves the user on the verification page; resending is rate-limited.
2. **Rate limiting is basic.** Fixed-window counters live in the database and key on the first
   `X-Forwarded-For` hop (or `REMOTE_ADDR`) or the phone number for OTP resends. Tune `RATE_LIMITS` for the
   expected traffic; this is not a substitute for a reverse-proxy/WAF rate limit. `purge_expired_data` clears
   old buckets.
3. **Terms are a draft** and need legal review. The statements "we do not sell your mobile number"
   and the data-use paragraph must match what you really do.
4. **Details to replace when available:** there is no public phone number or email listed yet; add real
   contact details before launch, and update the made-up numbers in the illustrative chart if you want a
   real crop shown (it is labelled as an illustration). Crop cards use text only; add real photos later
   if wanted.
5. **Plain ARIMA, no seasonality;** only Tamil Nadu cereals and millets. The baseline is seasonal (same month
   over recent years) and arrivals give a statewide supply signal, but the model itself is not a seasonal ARIMA,
   district arrivals are not used, and growth days are approximations.
6. **Many crops and districts are not forecast.** With the 10 Dec 2026 data only Bajra, Maize, Paddy (Common) and
   Ragi get forecasts, and only 22 district series (Maize 9, Paddy 9, Ragi 4). The pulses export gave no forecastable
   pulse: black gram stops in March 2026, green gram, cowpea and horse gram in 2024, and red gram has long gaps
   (section 6.8). Most districts show Tamil Nadu-wide picks; the home page now reports the district coverage count.
7. **Sowing windows, soil suitability and growing days are approximate**, based on simplified TNAU/ICAR
   package-of-practices ranges (see the source notes in `market/crop_profiles.py` and `market/growth_data.py`).
   They decide which crops appear, so verify them against the current TNAU guide (section 6.6).
8. **Irrigation and water need are collected but not used** in recommendations.
9. **Not production-ready out of the box.** `runserver` is for development. For a live site you need
   `DJANGO_DEBUG=0`, a real secret key, `collectstatic`, and a production server, plus HTTPS. Section 17 covers
   Render (web service) + Neon (PostgreSQL) + `render.yaml` daily/monthly cron jobs, which is the supported
   deployment path. The app sets secure cookie/HTTPS/HSTS flags when debug is off, and staff sign-in needs 30
   idle-minute sessions, 50-day message retention and 14-day deletion grace period enforced by running
   `purge_expired_data` daily - locally by Task Scheduler/cron, on Render via a Render Cron Job or external
   scheduler calling the POST endpoints in section 17 (see [docs/DATA_AND_ACCOUNTS.md](../DATA_AND_ACCOUNTS.md));
   Twilio logs and hosting backups still need an agreed deletion/retention process. Failed task runs alert
   `ALERT_WEBHOOK_URL` when configured. `requirements.txt` includes numpy/statsmodels/twilio/pyotp so the same
   code runs on the web service and in cron jobs.
10. **Public site localisation is a custom server-side catalog, not Django gettext.** Public pages, forms,
    errors, assistant replies and dynamic text switch between English and Tamil with `?lang=ta|en` or the
    `nt-lang` cookie (`market/localize.py`, `market/translations_ta.py`, `LanguageMiddleware`) and work without
    JavaScript; staff pages stay English. Any new English string missing from `translations_ta.py` or its
    patterns falls back to English, so translations must be updated with UI changes. SMS and the assistant follow
    the site language. The assistant (`/assistant/`) is rule-based and knows only the topics listed in
   `market/chatbot.py` (registration help, picks, crops, how forecasts work, SMS, privacy/contact); it is not a
   general-purpose AI and cannot change accounts.
11. **Display preferences are per browser/device** (`localStorage`), not per account, and the buttons need
    JavaScript; with no saved choice the site follows the OS dark-mode and higher-contrast settings.
12. **Terms re-acceptance** after a version bump is not implemented.
13. **Tamil text** (brand tagline, crop names, SMS) was written without a native review.
14. **Not affiliated:** the site mimics the *layout style* of a government portal. It uses no
    government logos or text, and says it is an independent student project. Keep it that way.

---

## 16. Command cheat sheet

Run from the project folder with the venv active.

```bash
python -m venv .venv && pip install -r requirements-pipeline.txt   # first time only
python manage.py runserver                          # start the site on http://127.0.0.1:8000
python manage.py migrate                            # apply database changes
python manage.py makemigrations market              # after editing models.py
python manage.py create_first_admin                 # one Owner admin (email + password + authenticator app)
python manage.py create_first_admin --recover       # server-side recovery for a locked-out Owner
python manage.py purge_expired_data [--dry-run]     # delete SMS logs > 50 days, due account deletions, expired invites/sessions/OTPs/rate buckets
python manage.py test market --settings=nilamtech.test_settings   # automated tests (SQLite, no PostgreSQL)
ruff check .                                        # lint (CI installs ruff; see pyproject.toml)
python manage.py shell                              # Python prompt with the database loaded

python scripts/clean_data.py [--input A.csv B.csv] [--output CLEAN.csv] [--keep-current-month] [--strict]
python manage.py import_market_data [CLEAN.csv]     # default: data/clean/tn_district_clean.csv
python manage.py reset_market_data [--yes] [--include-farmers]     # wipe market data, keep farmers
python manage.py seed_crop_profiles [--overwrite]   # sowing windows + soils from market/crop_profiles.py
python manage.py run_forecasts [--horizon 12 --min-obs 36 --max-stale-months 3 --max-gap 2 \
                                --min-gain-pct 5 --sow-lookahead 3 --workers N --district-arrivals]
python manage.py send_alerts --dry-run              # preview SMS
python manage.py send_alerts                        # send SMS

python scripts/forecast_arima.py                    # forecasts to CSV, no database
```

**Monthly routine:** export new district-level AgMarknet CSV(s) into `data/raw/` (or upload them at `/staff/data/`
and approve the cleaned batch) -> `import_market_data` -> `run_forecasts` -> `send_alerts --dry-run` -> check ->
`send_alerts`. **Daily:** `purge_expired_data` (enforces the 50-day SMS retention and 14-day account deletion
grace period, removes expired unused invites and expired sessions).

**Admin sign-in:** `/staff/login/` (email + password + authenticator code, any browser); forgot password at
`/staff/forgot/`. Invites and removals: `/staff/admins/`. Crop-data review: `/staff/data/`. Farmer
stop-SMS/deletion/edit: self-service at `/account/` and `/account/edit/` (SMS OTP) or an Owner at
`/staff/farmers/`.

**Start fresh:** `reset_market_data` -> `clean_data.py` -> `import_market_data` -> `run_forecasts`.
---

## 17. Deploying on Render + Neon

**Production setup:** the Django web service runs on **Render** at `https://nilamtech.onrender.com` (or a custom
domain), and the PostgreSQL database is hosted on **Neon**. Render installs `requirements.txt`, runs
`collectstatic` (static files are served by WhiteNoise), and starts the app with Gunicorn (`nilamtech.wsgi:application`).
The included `render.yaml` blueprint defines the web service, a daily purge cron job and a monthly
forecast + SMS cron job; you can also create those jobs by hand in Render.

**What changes from local:** `DJANGO_DEBUG=0`, a real `DJANGO_SECRET_KEY`, hosts/CSRF origins for the Render
domain, a Neon pooled `DATABASE_URL`, `OTP_BACKEND=twilio`, the `TWILIO_*` settings (including callback URLs),
`CRON_SECRET`, and optionally `ALERT_WEBHOOK_URL`.

### 17.1 Render web service settings

| Setting | Value |
|---|---|
| Environment / language | Python 3 |
| Build command | `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput` |
| Start command | `gunicorn nilamtech.wsgi:application` |
| Health check path (optional) | `/` |
| Auto-deploy | On, from the GitHub branch you deploy |

Render sets `RENDER_EXTERNAL_URL` and forwards `X-Forwarded-Proto: https`; `settings.py` trusts that header and
adds `RENDER_EXTERNAL_URL` to `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` automatically.

### 17.2 Environment variables (Render service)

| Variable | Value |
|---|---|
| `DJANGO_DEBUG` | `0` |
| `DJANGO_SECRET_KEY` | random 50+ characters (`python -c "import secrets; print(secrets.token_urlsafe(50))"`) |
| `DJANGO_ALLOWED_HOSTS` | `nilamtech.onrender.com` plus any custom domain (comma-separated) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://nilamtech.onrender.com` plus any custom domain (comma-separated) |
| `DATABASE_URL` | Neon **pooled** connection string, including `?sslmode=require` |
| `CRON_SECRET` | random 32+ characters for the `/tasks/*` endpoints; keep it empty to disable them (404) |
| `ALERT_WEBHOOK_URL` | optional Slack/Discord/HTTP endpoint for scheduled-task and cron-command failure alerts (JSON with `task`, `error`, `text`, `content`) |
| `OTP_BACKEND` | `twilio` in production (`console` only for local development) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | needed on the web service for OTP SMS and webhook signature checks, and in the monthly cron job for `send_alerts` |
| `TWILIO_MESSAGING_SERVICE_SID` or `TWILIO_FROM_NUMBER` | the sender for OTP and monthly SMS |
| `TWILIO_STATUS_CALLBACK_URL` | `https://nilamtech.onrender.com/sms/status/` |
| `TWILIO_INBOUND_WEBHOOK_URL` | `https://nilamtech.onrender.com/sms/inbound/` (also paste this into the Twilio number's inbound webhook setting) |

Do **not** set the local `POSTGRES_*` variables on Render when `DATABASE_URL` is set. The build fails if
`DJANGO_SECRET_KEY` is missing. Non-local database hosts default to `sslmode=require`, but keeping it in the
Neon URL is harmless and recommended.

### 17.3 First deploy and database setup

1. Create a Neon PostgreSQL project (nearest region, e.g. Mumbai/Singapore) and copy the **pooled**
   `DATABASE_URL` (it ends with `?sslmode=require`).
2. In Render, create a **Web Service** from the GitHub repository with the build/start commands above and add
   the environment variables. Deploy.
3. Apply migrations and seed the Neon database **from your PC** (Render builds never seed the database). Process
   environment variables override `.env`, so your local database is unaffected when they are unset:

   ```powershell
   cd "C:\Users\HOME\Documents\NilamTech"
   .\.venv\Scripts\Activate.ps1
   $env:DATABASE_URL = "postgresql://...neon.tech/neondb?sslmode=require"
   $env:DJANGO_SECRET_KEY = "any-non-empty-value-for-cli"
   python manage.py migrate
   python manage.py create_first_admin
   python manage.py import_market_data
   python manage.py run_forecasts
   ```

   If the live site already says "The first forecast is not ready yet", the database is empty or
   `DATABASE_URL` points at a different Neon branch — run the seeding steps against the exact URL Render uses.
4. Open `https://nilamtech.onrender.com/staff/login/` and sign in with the Owner account.

### 17.4 Daily retention purge

Enforce the 50-day SMS retention (and expired OTP/rate-limit cleanup) in one of these ways:

- **Render Cron Job / `render.yaml` (recommended):** the blueprint's `nilamtech-purge` job runs
  `python manage.py purge_expired_data` daily at 02:15 UTC. Running the command directly against the same Neon
  database and env vars also works from any server or Task Scheduler:
  ```bash
  python manage.py purge_expired_data
  ```
  Use the web service's environment variables (`DATABASE_URL`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`).
- **HTTP endpoint:** schedule a daily **POST** to
  `https://nilamtech.onrender.com/tasks/purge-expired-data/` with header
  `Authorization: Bearer <CRON_SECRET>`.
  - Returns 404 when `CRON_SECRET` is empty (disabled), 403 for a missing/wrong token, and 405 for GET.
  - Returns `{"ok": true, "output": [...]}` with counts only, never message contents.
  - A failed command returns 500 with `{"ok": false, "error": ...}` and posts the error to `ALERT_WEBHOOK_URL`
    if set. Direct cron commands (`render.yaml`) also post to `ALERT_WEBHOOK_URL` on failure.

Check it by hand:

```powershell
curl.exe -X POST -H "Authorization: Bearer <CRON_SECRET>" https://nilamtech.onrender.com/tasks/purge-expired-data/
```

The same POST + Bearer pattern works for `/tasks/run-forecasts/`, `/tasks/send-alerts/` and `/tasks/monthly/`
(runs `run_forecasts` then `send_alerts`). A timeout or failed command triggers the alert webhook.

### 17.5 Monthly data + SMS pipeline

Upload new AgMarknet CSVs at `/staff/data/` and approve the batch, or put them in `data/raw/` locally. Then run
the pipeline from your PC against Neon (install `requirements.txt`, then set `DATABASE_URL` and
`DJANGO_SECRET_KEY`):

```powershell
$env:DATABASE_URL = "postgresql://...neon.tech/neondb?sslmode=require"
$env:DJANGO_SECRET_KEY = "any-non-empty-value-for-cli"
python scripts/clean_data.py
python manage.py import_market_data
python manage.py run_forecasts
python manage.py send_alerts --dry-run
python manage.py send_alerts
```

The `render.yaml` blueprint also defines a monthly `nilamtech-monthly` cron job (03:00 UTC on the 1st) that runs
`run_forecasts --workers 2 && send_alerts`; upload/approve new data first, or call `/tasks/monthly/` from your own
scheduler. Twilio env vars are needed both on the web service (OTP SMS + webhooks) and where `send_alerts` runs.
Configure `TWILIO_STATUS_CALLBACK_URL` (`https://<host>/sms/status/`) and the inbound webhook
(`https://<host>/sms/inbound/`) in Twilio so delivery status and STOP replies reach the app.
