# NilamTech

Full documentation: [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) ·
Data, admin accounts and deletion policy: [docs/DATA_AND_ACCOUNTS.md](docs/DATA_AND_ACCOUNTS.md)

Forecast mandi demand (price + arrivals) with ARIMA, match it to crop growth time, SMS farmers what to plant.

## Setup
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-pipeline.txt   # web packages + numpy/statsmodels/twilio (needed for forecasts/SMS)
cp .env.example .env            # fill in DB + Twilio values

# PostgreSQL (once)
sudo -u postgres psql -c "CREATE USER nilamtech WITH PASSWORD 'change-me';"
sudo -u postgres psql -c "CREATE DATABASE nilamtech OWNER nilamtech;"

python manage.py makemigrations market
python manage.py migrate
python manage.py create_first_admin        # one Owner: email + password + authenticator app (TOTP)
```

## Pipeline
```bash
python scripts/clean_data.py                     # district-level AgMarknet CSVs in data/raw/ -> data/clean/tn_district_clean.csv
python scripts/forecast_arima.py                 # optional: forecast straight from the CSV, no DB
python manage.py import_market_data              # load cleaned CSV (+ sowing/soil profiles) into PostgreSQL (re-runnable)
python manage.py run_forecasts                   # fit ARIMA per district + Tamil Nadu-wide, store forecasts + recommendations
python manage.py reset_market_data               # (when starting over) wipe market data, keep farmers
python manage.py send_alerts --dry-run           # preview SMS text
python manage.py send_alerts                     # send via Twilio
python manage.py runserver                       # website (see Pages below)
```
Schedule `import_market_data`, `run_forecasts`, `send_alerts` monthly (cron / systemd timer) once new AgMarknet data lands.
Schedule `python manage.py purge_expired_data` **daily**: it deletes SMS logs older than 50 days, expired unused admin invites and expired sessions.

Admins use the staff area at `/staff/login/` (email + password + authenticator code, any browser). The first
Owner is created with `create_first_admin`; Owners invite further admins from `/staff/admins/`. Crop CSV uploads,
manual row entry and approval happen at `/staff/data/`. Data storage, roles and deletion steps are documented in
[docs/DATA_AND_ACCOUNTS.md](docs/DATA_AND_ACCOUNTS.md).

## Pages
| URL | What it is |
|---|---|
| `/` | Home: hero slider, picks table for a chosen district and soil (live from the latest forecast run), market-updates ticker, crops covered |
| `/how-it-works/` | Plain-language explanation of ARIMA and how a forecast becomes advice |
| `/register/` | 3-step registration: about you -> your land -> terms and consent |
| `/assistant/` | Rule-based assistant: ask about crop picks for your district/soil, how forecasts work, SMS alerts, or deleting your data (also available as a chat widget on public pages; nothing you type is stored) |
| `/terms/` | Full terms and disclaimers (same text as step 3 of registration) |
| `/credits/` | Quiet student-project page (Envision 2K26), linked only from the footer |
| `/staff/login/` | Admin sign-in: email + password + authenticator code |
| `/staff/join/` | Admin account creation with a single-use invite code from an Owner |
| `/staff/` | Online staff dashboard: latest forecast status, pending crop-data batches, farmer/SMS totals (Owners) |
| `/staff/data/` | Crop data: upload AgMarknet CSV or enter one row, then review and approve/reject |
| `/staff/messages/` | Owners only: recent SMS message history with masked phone numbers, delivery status and district/status filters |
| `/staff/admins/` | Owners only: invite, list and remove admins |
| `/staff/farmers/` | Owners only: stop SMS or delete all data for a verified farmer request |
| `/admin/` | Django database admin, Owners only, behind the staff sign-in |

Every public page has display options in the header: **Dark mode**, **High contrast**, **E-reader** (calm serif
layout with static lists and no floating chat) and text size A-/A/A+. Choices are saved in the browser; with no saved
choice the site follows the device's dark-mode and higher-contrast settings.

Front-end files: `market/static/market/style.css`, `app.js`, placeholder images in `market/static/market/img/`
(replace `hero-1..4.svg` and `card-placeholder.svg` with real photos; keep the same file names or edit `home.html`).

Terms text lives in `market/templates/market/_terms_body.html`. When you change it materially, bump
`TERMS_VERSION` in `market/models.py`; each farmer's accepted version and time are stored on their record.

After pulling this update run `python manage.py migrate` (brings the database up to date with staff accounts/invites, pending crop-data batches and their review audit fields, deletion records, and all earlier schema changes). Run `python manage.py test market --settings=nilamtech.test_settings` to check everything locally (uses SQLite, no PostgreSQL needed).

**Local Windows check:** open PowerShell in the project folder, activate the virtual environment with
`.\.venv\Scripts\Activate.ps1`, then run `python manage.py migrate`, `python manage.py purge_expired_data --dry-run`
and (when the preview looks right) `python manage.py purge_expired_data`. To run the cleanup daily, create a Task
Scheduler task with Program `.venv\Scripts\python.exe`, Arguments `manage.py purge_expired_data`, and Start in the
project folder; tick "Run task as soon as possible after a scheduled start is missed". If the task fails with
`ImproperlyConfigured`, make sure the `.env` file exists in the project folder (the command loads settings from there).
The dashboard/message history and assistant need no migration of their own.

## Deploy on Vercel + Neon
The repo is Vercel-ready. Vercel installs `requirements.txt` (web packages only), runs `collectstatic`, routes
requests to `nilamtech/wsgi.py`, and registers a daily cron in `vercel.json` for the 50-day retention purge.
`setup_all.py` is local-only and is not used by Vercel.

1. Create a Neon PostgreSQL database and copy its pooled `DATABASE_URL` (with `?sslmode=require`).
2. Import this repository in Vercel and add environment variables (Production and Preview):
   `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY` (50+ random chars), `DJANGO_ALLOWED_HOSTS=<project>.vercel.app`,
   `DJANGO_CSRF_TRUSTED_ORIGINS=https://<project>.vercel.app`, `DATABASE_URL=<Neon pooled URL>`, and
   `CRON_SECRET` (32+ random chars). Vercel's `VERCEL_URL` is trusted automatically; add your custom domain to both
   host/origin variables when you attach one.
3. Apply migrations and seed the cloud DB from your PC (process env vars override `.env`):
   ```powershell
   $env:DATABASE_URL = "postgresql://...neon.tech/neondb?sslmode=require"
   $env:DJANGO_SECRET_KEY = "any-non-empty-value-for-cli"
   python manage.py migrate
   python manage.py create_first_admin
   python manage.py import_market_data
   python manage.py run_forecasts
   ```
4. Open `https://<project>.vercel.app/staff/login/`. Test the cron with
   `curl.exe -H "Authorization: Bearer <CRON_SECRET>" https://<project>.vercel.app/tasks/purge-expired-data/`.
5. Run the monthly pipeline (`import_market_data` -> `run_forecasts` -> `send_alerts`) from your PC or CI against
   the same `DATABASE_URL`; it needs `requirements-pipeline.txt` and is not part of the Vercel web bundle.

Limits to know: CSV uploads are capped at 4 MB (Vercel request limit is 4.5 MB); Hobby cron runs once a day within
the scheduled hour; Hobby functions run up to 60 s (`vercel.json`). Full details in
[docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) section 17.

## How the recommendation works
For each crop with enough recent history: forecast monthly modal price -> sow month = next month ->
harvest month = sow + ceil(avg_growth_days / 30) -> compare forecast price at harvest vs the last 12 months'
average. Crops whose expected price is >= 5% above that average are ranked and texted.

## Known gaps / next steps
- avg_growth_days are approximate (see `market/growth_data.py`) - replace with exact ICAR/TNAU figures.
- Phone numbers are not verified (add Twilio Verify OTP at registration). There is no self-service unsubscribe link yet; an Owner can stop SMS or delete a verified farmer at `/staff/farmers/` (see [docs/DATA_AND_ACCOUNTS.md](docs/DATA_AND_ACCOUNTS.md)).
- India SMS via Twilio needs DLT sender/template registration - sort this before launch.
- Tamil SMS text should be reviewed by a native speaker.
- Plain ARIMA ignores yearly seasonality; try SARIMAX (seasonal_order=(1,0,1,12)) and compare backtest MAPE.
