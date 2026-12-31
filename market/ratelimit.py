"""Small database-backed fixed-window rate limiter.

Used for public forms, assistant requests, staff sign-in and Twilio webhooks. The bucket table
is shared by every Gunicorn worker, so limits hold across processes. Callers should catch
database errors? The helper is deliberately simple and safe to call from views.
"""
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import RateLimitBucket


def client_ip(request) -> str:
    """Best-effort client address: first X-Forwarded-For hop, else REMOTE_ADDR."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or "unknown"


def allow(request, scope: str, identity: str = "") -> bool:
    """Return True when this request is within the configured limit for `scope`.

    The limit tuple comes from settings.RATE_LIMITS[scope] = (max_requests, window_seconds).
    """
    limit, window_seconds = settings.RATE_LIMITS.get(scope, (60, 60))
    who = identity or client_ip(request)
    key = f"{scope}:{who}"[:255]
    now = timezone.now()
    with transaction.atomic():
        try:
            bucket = RateLimitBucket.objects.select_for_update().get(key=key)
        except RateLimitBucket.DoesNotExist:
            try:
                RateLimitBucket.objects.create(key=key, window_start=now, count=1)
                return True
            except IntegrityError:
                bucket = RateLimitBucket.objects.select_for_update().get(key=key)
        if now - bucket.window_start >= timedelta(seconds=window_seconds):
            bucket.window_start = now
            bucket.count = 1
            bucket.save(update_fields=["window_start", "count"])
            return True
        if bucket.count >= limit:
            return False
        bucket.count += 1
        bucket.save(update_fields=["count"])
        return True


def reset(scope: str, identity: str = "") -> None:
    """Clear a bucket (used by tests)."""
    if identity:
        RateLimitBucket.objects.filter(key=f"{scope}:{identity}"[:255]).delete()
    else:
        RateLimitBucket.objects.filter(key__startswith=f"{scope}:").delete()
