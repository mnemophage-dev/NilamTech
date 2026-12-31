"""Phone-ownership OTPs: create a one-time code, deliver it, and verify it.

The code is stored as an HMAC hash keyed by Django's SECRET_KEY. Delivery uses Twilio via
market.sms.send_sms; in local development OTP_BACKEND=console writes the code to the logger,
and the test suite uses OTP_BACKEND=locmem, which appends messages to OUTBOX.
"""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import PhoneVerification

logger = logging.getLogger(__name__)

# Test helper: locmem delivery appends {"phone": ..., "body": ...} dictionaries here.
OUTBOX = []


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(phone: str, purpose: str, code: str) -> str:
    message = f"{purpose}:{phone}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def _message(code: str) -> str:
    return f"NilamTech code {code}. Valid for 10 minutes. Do not share it. Reply STOP to stop messages."


def deliver(phone: str, code: str) -> bool:
    """Send the code using the configured backend. Returns False on delivery failure."""
    body = _message(code)
    backend = getattr(settings, "OTP_BACKEND", "twilio")
    if backend == "locmem":
        OUTBOX.append({"phone": phone, "body": body, "code": code})
        return True
    if backend == "console":
        logger.warning("OTP for %s: %s", phone, code)
        return True
    try:
        from .sms import send_sms
        send_sms(phone, body)
        return True
    except Exception as exc:  # noqa: BLE001 - delivery failure must not crash the page
        logger.error("Could not send OTP to %s: %s", phone, exc)
        return False


def issue(phone: str, purpose: str, action: str = "", deliver_sms: bool = True):
    """Create a fresh verification row (invalidating older unused ones) and optionally send it."""
    now = timezone.now()
    PhoneVerification.objects.filter(
        phone=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=now)
    code = generate_code()
    verification = PhoneVerification.objects.create(
        phone=phone, purpose=purpose, action=action,
        code_hash=hash_code(phone, purpose, code),
        expires_at=now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS),
    )
    ok = deliver(phone, code) if deliver_sms else True
    return verification, ok


def check(verification: PhoneVerification, code: str) -> bool:
    """Validate `code` for a verification row. Enforces expiry, one use and attempt limit."""
    code = (code or "").strip()
    now = timezone.now()
    if verification.consumed_at or verification.expires_at <= now:
        return False
    if verification.attempts >= settings.OTP_MAX_ATTEMPTS:
        return False
    if not (len(code) == 6 and code.isdigit()):
        verification.attempts += 1
        verification.save(update_fields=["attempts"])
        return False
    expected = verification.code_hash
    actual = hash_code(verification.phone, verification.purpose, code)
    if not hmac.compare_digest(expected, actual):
        verification.attempts += 1
        verification.save(update_fields=["attempts"])
        return False
    verification.consumed_at = now
    verification.save(update_fields=["consumed_at"])
    return True


def latest(phone: str, purpose: str):
    return (PhoneVerification.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at").first())
