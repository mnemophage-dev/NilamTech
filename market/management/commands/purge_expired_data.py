from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from market.alerts import alert_on_failure
from market.models import (AdminInvite, DeletionRecord, Farmer, PhoneVerification, RateLimitBucket,
                           SMSLog)


class Command(BaseCommand):
    help = ("Delete data past its retention: SMS/message records older than SMS_RETENTION_DAYS, "
            "farmers whose deletion grace period has ended, unused admin invites past expiry, "
            "and expired sessions. Safe to run daily.")

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="report what would be deleted, delete nothing")

    def handle(self, *args, dry_run, **opts):
        with alert_on_failure("purge"):
            self._handle(*args, dry_run=dry_run, **opts)

    def _handle(self, *args, dry_run, **opts):
        now = timezone.now()
        cutoff = now - timedelta(days=settings.SMS_RETENTION_DAYS)
        sms = SMSLog.objects.filter(sent_at__lt=cutoff)
        due_farmers = list(Farmer.objects.filter(deletion_scheduled_for__lte=now).values_list("pk", flat=True))
        invites = AdminInvite.objects.filter(used_at__isnull=True, expires_at__lte=now)
        sessions = Session.objects.filter(expire_date__lte=now)
        verifications = PhoneVerification.objects.filter(expires_at__lte=now)
        buckets = RateLimitBucket.objects.filter(window_start__lt=now - timedelta(days=1))
        counts = [("SMS/message logs", sms.count()),
                  ("accounts past their deletion grace period", len(due_farmers)),
                  ("unused expired admin invites", invites.count()),
                  ("expired sessions", sessions.count()),
                  ("expired phone verification codes", verifications.count()),
                  ("old rate-limit buckets", buckets.count())]
        for name, n in counts:
            self.stdout.write(f"{'Would delete' if dry_run else 'Deleting'} {n} {name}")
        if dry_run:
            return
        with transaction.atomic():
            for pk in due_farmers:
                deleted, _ = Farmer.objects.filter(pk=pk).delete()
                if deleted:
                    DeletionRecord.objects.create(kind="farmer", reason="self-service", by=None)
        sms.delete()
        invites.delete()
        sessions.delete()
        verifications.delete()
        buckets.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Retention cleanup done (messages kept for {settings.SMS_RETENTION_DAYS} days; "
            f"account deletions after {settings.ACCOUNT_DELETION_GRACE_DAYS} days)."))
