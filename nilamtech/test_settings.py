"""Settings for the automated test suite: SQLite in memory, no HTTPS redirect, fast password hash.

Run:  python manage.py test --settings=nilamtech.test_settings
"""
import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key")
os.environ.setdefault("DJANGO_DEBUG", "0")

from .settings import *  # noqa: E402,F401,F403

SECRET_KEY = "test-only-secret-key"
ALLOWED_HOSTS = [
    'nilamtech.onrender.com',
    'localhost',
    '127.0.0.1',
]
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Never call Twilio from tests: OTPs go to market.otp.OUTBOX instead.
OTP_BACKEND = "locmem"
TWILIO_ACCOUNT_SID = ""
TWILIO_AUTH_TOKEN = ""
TWILIO_MESSAGING_SERVICE_SID = ""
TWILIO_FROM_NUMBER = ""
TWILIO_STATUS_CALLBACK_URL = ""
CRON_SECRET = ""
