# Data storage, accounts and deletion (internal)

> **For the NilamTech team.** This is the internal reference for what the service stores, who can access it,
> and how it is deleted. The short farmer-facing summary is in [README.md](../README.md#sms-alerts-and-your-data).

This is the single source of truth for what NilamTech stores, where it lives, who can see it, and how it is
deleted. Protection of farmer data comes first: collect only what is needed, keep it for a defined time, and
delete it on a verified request.

## 1. Where data lives

| Place | What is there |
|---|---|
| PostgreSQL database | All application data: farmers, SMS/message records, staff accounts, invites, crop data, forecasts. Connection details come from `.env` (never committed). |
| `django_session` table (same database) | One row per browser session. Holds the signed-in user id, an MFA marker and, while an invitee is on the join page, a temporary authenticator key. |
| Twilio | If SMS is enabled, Twilio keeps its own copy of the destination number, message text and delivery status. |
| Hosting backups | Copies of the database taken by your hosting provider or backup schedule. |
| Web-server logs | Request paths, status codes and IP addresses. Do not enable logging of request bodies or form data. |

No farmer data is written to files in the project folder (`data/` holds market prices only) and no farmer
passwords exist because farmers sign in to self-service actions with a one-time SMS code, not a password.

## 2. Data inventory and retention

| Data | Table (`market_*` unless noted) | Fields | Kept until |
|---|---|---|---|
| Farmer details | `farmer` (+ `farmer_crops_of_interest` join table) | name, phone, language, district, village, land area/unit, soil, irrigation, crop choices, SMS consent, terms version and time, active flag, registered time; while a deletion is pending also request/scheduled times, recovery token and previous SMS consent | Self-service deletion request, erased **14 days** later unless recovered on `/account/`; staff deletion is immediate. "Stop SMS" only turns off `sms_consent` and keeps the account. |
| SMS / message records | `smslog` | farmer link, forecast-run link, message body, Twilio id, status, error, sent time | **50 days after sending** (automatic purge), or immediately when the farmer is deleted or `reset_market_data` wipes market data. |
| Phone verification codes | `phoneverification` | phone number, purpose (`register` / `account` / `edit`), action (stop/delete/recover), HMAC-SHA256 hash of the 6-digit code, created/expiry/used times, attempt count | Codes expire after **10 minutes** and can be used once (5 attempts maximum). Expired rows are removed by `purge_expired_data`; unused rows are invalidated (marked used) when a new code is requested. No plain code is stored. |
| Rate-limit counters | `ratelimitbucket` | hashed/opaque key built from scope + client IP (or phone), window start, request count | Fixed-window counters for public forms, OTP screens, assistant, staff sign-in and Twilio webhooks. Buckets older than **1 day** are removed by `purge_expired_data`. |
| Admin login account | `auth_user` | email as username, password hash (never plain text), staff/superuser flags, last login | Admin removal, then anonymised (see section 5). |
| Admin security profile | `staffprofile` | role (`owner` / `data`), TOTP authenticator secret, last used code step, failure count, lock time | Deleted when the admin is removed. The TOTP secret must be stored so codes can be checked; it is not encrypted, so database access must be restricted. |
| Admin invites | `admininvite` | email, role, SHA-256 hash of invite code, creator, expiry, used time | Unused invites are deleted when they expire (48 hours). Used invites stay as an audit row with the email cleared and only the code hash kept. |
| Crop-data batches | `pendingbatch` | source name, crop rows, dropped-row counts, status, submitting and reviewing admin, timestamps | Retained as an audit trail. Contains crop data only, never personal data. |
| Deletion proof | `deletionrecord` | kind (`farmer` / `admin`), reason, admin id (empty for self-service), time | Kept indefinitely. Contains no name, phone number or other personal details. |
| Sessions | `django_session` | login state, temporary signup authenticator key | 30 idle minutes; expired rows removed by `purge_expired_data`. |
| Django admin history | `django_admin_log` | which admin changed which record | Kept with admin actions. Migration `0005` scrubbed old farmer entries; new farmer entries show only `Farmer #<id>`, and change messages list field names only, not values. |

**Admin roles**

- **Owner** — everything: crop data, admins, farmer requests, and the Django database admin at `/admin/`.
- **Data admin** — crop data only: upload, manual entry, review/approve/reject. Cannot open `/admin/`, `/staff/admins/` or `/staff/farmers/`.

**Current retention constants:** `SMS_RETENTION_DAYS = 50` and `ACCOUNT_DELETION_GRACE_DAYS = 14` in
`nilamtech/settings.py`.

## 3. Admin accounts: creating and signing in

There is no public admin sign-up.

1. **Create the one starting Owner** from the server's command line:
   ```bash
   python manage.py create_first_admin
   ```
   It asks for an email, a password and a 6-digit code from a new authenticator (TOTP) setup key. To reset a
   locked-out Owner from the server, run `python manage.py create_first_admin --recover`.
2. **Owner invites further admins** at `/staff/admins/`: enter their email and role (Data admin or Owner).
   - The invite code is shown **once**; only its hash is stored.
   - It works once, only for that email, and expires after **48 hours**.
   - Creating a new invite for the same email cancels any earlier unused invite for that email.
3. **The invitee joins** at `/staff/join/`: the page shows a new authenticator setup key; they enter the invite
   code, email, a password and a 6-digit code from their authenticator app.
4. **Sign in from any computer or phone browser** at `/staff/login/` with email + password + current
   authenticator code. No device is pre-trusted; the authenticator app is the second factor.
   - Five wrong tries lock that account for 15 minutes.
   - Sign-in and password-reset requests are also rate-limited per IP (default 20 per 15 minutes).
   - **Forgot password:** at `/staff/forgot/` an admin enters their email, a current authenticator code and a new
     password. The code is single-use (the same time-step cannot be replayed), and the password must pass Django's
     validators. `create_first_admin --recover` remains the server-side fallback for a locked-out Owner.
   - Sessions end after **30 idle minutes**; every request resets the idle timer.
   - Sign out is a POST form (button in the staff header).
5. **Django admin (`/admin/`)** is an Owner-only tool behind the same staff sign-in. `/admin/login/` redirects to
   `/staff/login/`; access requires a superuser account with an active MFA session. Old `createsuperuser`
   accounts have no staff profile, so they cannot reach `/admin/`. You can deactivate leftovers with:
   ```bash
   python manage.py shell -c "from django.contrib.auth.models import User; print(User.objects.filter(is_superuser=True, staff__isnull=True).update(is_active=False, is_staff=False, is_superuser=False))"
   ```
6. **Update profile fields** (display names, sowing seasons, soil fit) in `/admin/` or by editing
   `market/crop_profiles.py` and running `seed_crop_profiles --overwrite`. Crop-data entry should go through
   `/staff/data/` so it is cleaned and reviewed.

Production requirements: HTTPS (`DJANGO_DEBUG=0`), a strong `DJANGO_SECRET_KEY`, correct
`DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`. With `DJANGO_DEBUG=0`, session/CSRF cookies are
HTTPS-only, HTTP requests redirect to HTTPS and HSTS is on. **Never run production with debug on**; set
`DJANGO_DEBUG=0` in `.env`.

## 4. Changing or deleting a farmer (user request)

### Self-service on the public website

Farmers can stop SMS, request deletion or cancel a pending deletion at `/account/` (no login and no team
contact), and edit their own details at `/account/edit/`. Every action requires a 6-digit SMS code sent to the
registered number first:

1. Enter the registered mobile number (10 digits are enough; `+91` is ignored).
2. Choose one action:
   - **Stop SMS alerts** – sets `sms_consent = false`; the account and land details stay. Immediate after the
     code is confirmed.
   - **Delete my account and all data** – stops SMS immediately and schedules deletion **14 days** later
     (`deletion_scheduled_for`, `deletion_requested_at`, a random `deletion_token`, and the previous SMS consent
     so recovery can restore it). The farmer row, crop choices and SMS logs stay in the live database during
     the grace period; `purge_expired_data` erases them once the 14 days are over.
   - **Cancel a pending deletion** – within the 14 days, clears the pending deletion fields and restores the
     previous SMS consent. The confirmation page also shows a one-click recovery link
     (`/account/recover/<token>/`) that does the same.
3. Tick the confirmation box and apply. We text a 6-digit code valid for 10 minutes (5 attempts, single use).
   Enter it on the verification page. The page offers a **Send a new code** button, which invalidates the old
   code.
4. For **Edit details** (`/account/edit/`), the farmer enters their number, confirms the code and can then update
   name, language, district, village, land, soil, water source, crops and SMS consent. The edit session lasts
   15 minutes and is cleared on save. The mobile number itself cannot be changed there; a new number registers
   separately.

The page never reveals whether a number is registered: an unknown number gets the same "Check your phone"
verification page, but no SMS is sent. The stop and recover actions happen after the code is confirmed;
deletion is carried out after 14 days by the daily purge command. Verified deletion leaves one
`DeletionRecord` row (kind `farmer`, reason `self-service`, by empty, time) with no personal details. A recovery
link is rejected once the 14 days have passed. SMS replies are not accepted; stopping SMS or deleting an
account is done only through the website `/account/` form (or an Owner in the staff dashboard).

Public forms, OTP screens, the assistant, staff sign-in and Twilio webhooks are rate-limited by the
database-backed fixed window in `market/ratelimit.py` (limits in `settings.RATE_LIMITS`), so limits hold across
web workers.

### Staff override

An Owner can also do this at `/staff/farmers/` (for example when a farmer contacts the team directly):

1. Confirm the request really comes from the owner of the number — for example, call the number back. Never
   act on an email or SMS forwarding alone.
2. Enter the registered mobile number (10 digits are enough; `+91` is ignored).
3. Choose one action:
   - **Stop SMS alerts** — sets `sms_consent = false`; the account and land details stay.
   - **Delete all data** — deletes the farmer row, their crop choices and all their SMS logs immediately.
4. Tick the confirmation box and apply.

What remains after a staff "Delete all data": one `DeletionRecord` row (kind `farmer`, reason `user request`,
admin id, time — no personal details) and non-personal market/forecast data. Nothing else in the live database
identifies that farmer.

Deleting a farmer in Django admin is disabled on purpose so every deletion goes through one of these pages and
leaves a record.

## 5. Removing an admin

Only an Owner can do this, at `/staff/admins/`:

1. Choose **Remove…** next to the admin, then confirm on the next screen. Self-removal is blocked, and the
   last Owner can never be removed.
2. The account is disabled immediately and its sessions stop working. Its username becomes `removed-<id>`;
   email, first name and last name are erased; the password is made unusable. The `staffprofile` row (role and
   authenticator secret) is deleted.
3. A `DeletionRecord` row is added (kind `admin`, reason `removed by owner`, by, time) with no personal
   details. Invites they created stay as audit rows without the invitee email once used.
4. To bring the same person back, invite them again like any new admin.

## 6. Automatic retention cleanup

Run daily (and after any big cleanup) on the server:

```bash
python manage.py purge_expired_data --dry-run   # show what would be deleted
python manage.py purge_expired_data             # delete it
```

It removes:

- SMS/message logs whose `sent_at` is older than **50 days**;
- farmers whose self-service deletion grace period (**14 days**) has ended, with their crop choices and SMS logs,
  adding one no-PII `DeletionRecord` each (reason `self-service`);
- unused admin invites past their 48-hour expiry (this also deletes the invited email);
- expired session rows;
- expired phone-verification codes (10-minute lifetime);
- rate-limit buckets older than 1 day.

Suggested schedule (pick one):

- Linux/macOS cron, daily at 02:15:
  ```
  15 2 * * * cd /path/to/nilamtech && .venv/bin/python manage.py purge_expired_data >> /var/log/nilamtech-purge.log 2>&1
  ```
- Windows Task Scheduler: daily action, program `.venv\Scripts\python.exe`, arguments `manage.py purge_expired_data`,
  "Start in" = project folder.

`send_alerts` still prevents duplicate texts for the current forecast run because a run's SMS logs exist
during the normal monthly cycle; do not reuse an old forecast run for sending.

## 7. Copies outside this database

Deleting in the live database does **not** delete copies elsewhere. Handle them like this:

- **Twilio** — message logs (number, body, status) are kept by Twilio under the account's own retention.
  Delete the records in the Twilio Console (Monitor → Logs → Messaging, or use Twilio's deletion API/support
  for bulk removal) when a farmer exercises deletion, or at least when your retention period ends.
- **Backups** — backups are taken by your hosting provider or backup schedule and expire under that schedule.
  Record the schedule here once chosen. A deleted farmer may still be inside an older backup until it rotates
  out. If you restore a backup, immediately re-apply any deletions and run `purge_expired_data` before opening
  the site again, and do not expose old backups to more people than the live database.
- **Web-server logs** — contain IP addresses and URLs, not farmer form contents. Keep their retention short
  according to your hosting policy.

## 8. Access rules and residual risks

- Least privilege: Data admins cannot see farmer records or manage accounts; Owner actions are limited to the
  Owner role. Message history at `/staff/messages/` is Owner-only, shows only masked phone numbers plus the
  message text/status, and never exposes full numbers, names or addresses. Full details stay behind `/admin/`.
- The public assistant (`/assistant/` and the chat widget) follows fixed rules, reads only the latest forecast and
  crop list, never writes to the database, never stores questions, and never returns farmer data or admin links.
- No personal data in deletion records, audit rows, batch rows or log messages written by this app.
- Secrets live in `.env` only; `.env` is git-ignored. Never paste `.env` or admin credentials into chat, issues
  or commits.
- Passwords are hashed by Django; invite codes and MFA codes are never stored in plain text (only the invite
  hash and the TOTP secret are kept). Farmer SMS OTPs are stored only as an HMAC-SHA256 hash keyed by
  `DJANGO_SECRET_KEY`, with a 10-minute expiry, 5-attempt limit and single use.
- The Twilio delivery-status webhook verifies the `X-Twilio-Signature` header against `TWILIO_AUTH_TOKEN`; it is
  closed (403) when no token is configured. There is no inbound SMS webhook (`/sms/inbound/` returns 404), so
  replies cannot stop alerts or delete accounts. Failure alerts for scheduled tasks are posted best-effort to
  `ALERT_WEBHOOK_URL` and never contain farmer personal data beyond the task error text.
- Residual risk: the TOTP secret is stored unencrypted in `staffprofile` so codes can be verified. Protect the
  database and backups with strong access control and encryption at rest. If the database is exposed, force
  Owner recovery (`create_first_admin --recover`) and re-invite Data admins.
- HTTPS is mandatory in production; without it, passwords, cookies, OTPs and TOTP codes can be intercepted.

### Hosted (Render + Neon) notes

- The web service runs on **Render** (`https://nilamtech.onrender.com`); PostgreSQL is hosted on **Neon** and
  connected through `DATABASE_URL`. Deployment settings live in `render.yaml`.
- The daily 50-day purge must be scheduled outside the web process: either a Render Cron Job running
  `python manage.py purge_expired_data` with the same env vars, or a daily **POST** to
  `/tasks/purge-expired-data/` with `Authorization: Bearer <CRON_SECRET>`. GET is rejected (405). Keep
  `CRON_SECRET` set in Render's environment, or the endpoint answers 404 and nothing is purged automatically.
  The included `render.yaml` defines the web service plus daily purge and monthly pipeline cron jobs. See
  [DOCUMENTATION.md](technical/DOCUMENTATION.md#174-daily-retention-purge).
- `requirements.txt` now includes the forecasting and Twilio packages, so the web service and cron jobs install
  everything they need. The monthly forecast/SMS commands can run as a Render Cron Job (or from a trusted PC/CI
  against the hosted `DATABASE_URL`); the HTTP task endpoints also exist (`POST /tasks/run-forecasts/`,
  `/tasks/send-alerts/`, `/tasks/monthly/`) behind the same Bearer token. Failed task runs, failed cron commands
  and failed SMS sends in `send_alerts` are reported best-effort to `ALERT_WEBHOOK_URL` if set (JSON with
  `task`/`error` and Slack/Discord-ready `text`/`content`).
- Set `TWILIO_STATUS_CALLBACK_URL` to `https://<host>/sms/status/` so delivery status reaches the app. Do not
  configure an inbound SMS webhook; replies are not accepted and `/sms/inbound/` is disabled.
- The hosted Neon database keeps its own backups/history beyond the 50-day window; configure Neon's history
  retention / backup policy according to your deletion commitments (section 7).

## 9. Setup and check after this update

```bash
python manage.py migrate
python manage.py create_first_admin          # once, if no Owner exists yet
python manage.py purge_expired_data --dry-run
python manage.py test market --settings=nilamtech.test_settings
```

SMS retention is enforced by the scheduled cleanup command; until that schedule is set up, run
`purge_expired_data` manually at least monthly.
