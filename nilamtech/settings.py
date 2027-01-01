import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Fail closed: if DJANGO_DEBUG is not set, run as production (0). .env.example sets 1 for local work.
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY")
ALLOWED_HOSTS = [h.strip() for h in os.environ.get(
    "DJANGO_ALLOWED_HOSTS", "nilamtech.onrender.com,localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
# Render sets RENDER_EXTERNAL_URL (e.g. https://nilamtech.onrender.com); trust it automatically when present.
RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL", "").strip()
if RENDER_EXTERNAL_URL:
    _render_host = urlparse(RENDER_EXTERNAL_URL).hostname
    if _render_host and _render_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_render_host)
    if RENDER_EXTERNAL_URL not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(RENDER_EXTERNAL_URL)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "market",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", 
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "market.middleware.LanguageMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "nilamtech.urls"
WSGI_APPLICATION = "nilamtech.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "market.context_processors.localization",
    ]},
}]

def _database_config():
    """PostgreSQL from DATABASE_URL (Neon on Render) when set, otherwise the POSTGRES_* variables.

    Remote hosts (Neon, any hosted Postgres) require TLS, so sslmode defaults to "require" unless the URL
    or POSTGRES_SSLMODE says otherwise. Localhost keeps its previous behaviour.
    """
    local_hosts = ("", "localhost", "127.0.0.1", "::1")
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("postgres", "postgresql"):
            raise ImproperlyConfigured("DATABASE_URL must start with postgres:// or postgresql://")
        host = parsed.hostname or ""
        query = parse_qs(parsed.query)
        sslmode = (query.get("sslmode") or [os.environ.get("POSTGRES_SSLMODE", "")])[0]
        if not sslmode and host not in local_hosts:
            sslmode = "require"
        config = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": host,
            "PORT": str(parsed.port or 5432),
        }
    else:
        host = os.environ.get("POSTGRES_HOST", "localhost")
        sslmode = os.environ.get("POSTGRES_SSLMODE", "")
        if not sslmode and host not in local_hosts:
            sslmode = "require"
        config = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "nilamtech"),
            "USER": os.environ.get("POSTGRES_USER", "nilamtech"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": host,
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    if sslmode:
        config["OPTIONS"] = {"sslmode": sslmode}
    return config


DATABASES = {"default": _database_config()}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Staff sessions end after 30 idle minutes. SESSION_SAVE_EVERY_REQUEST makes each request
# push the expiry forward, so the timeout is idle time rather than total time.
SESSION_COOKIE_AGE = 30 * 60
SESSION_SAVE_EVERY_REQUEST = True
if not DEBUG:
    # Hosted behind a TLS-terminating proxy (Render, nginx): trust its X-Forwarded-Proto header so
    # Secure cookies and CSRF checks see HTTPS instead of looping on the SSL redirect.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 3600

# An external scheduler (Render Cron Job, GitHub Actions, etc.) calls POST /tasks/* with
# "Authorization: Bearer <CRON_SECRET>".
CRON_SECRET = os.environ.get("CRON_SECRET", "").strip()
# Optional webhook called with a small JSON body when a scheduled task fails.
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "").strip()

# OTP delivery for phone verification: "twilio" sends SMS, "console" logs the code (local dev).
OTP_BACKEND = os.environ.get("OTP_BACKEND", "console" if DEBUG else "twilio").strip().lower()
OTP_EXPIRY_SECONDS = 10 * 60
OTP_MAX_ATTEMPTS = 5

# Simple database-backed rate limits (requests per window). Tune with care.
RATE_LIMITS = {
    "account": (10, 10 * 60),        # public /account/ and OTP verification
    "register": (20, 60 * 60),       # public registration and OTP verification
    "edit": (10, 10 * 60),           # self-service profile edit
    "assistant": (60, 60),           # assistant endpoint per IP
    "staff_login": (20, 15 * 60),    # staff sign-in/forgot-password per IP
    "sms_webhook": (600, 60),        # Twilio callbacks per IP
}

# SMS / message records are kept for this many days, then removed by `manage.py purge_expired_data`.
SMS_RETENTION_DAYS = 50

# Self-service account deletion takes effect after this many days; the farmer can recover until then.
ACCOUNT_DELETION_GRACE_DAYS = 14

# Twilio - use a Messaging Service SID (preferred) or a from-number
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_MESSAGING_SERVICE_SID = os.environ.get("TWILIO_MESSAGING_SERVICE_SID", "")
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "")
TWILIO_STATUS_CALLBACK_URL = os.environ.get("TWILIO_STATUS_CALLBACK_URL", "").strip()
