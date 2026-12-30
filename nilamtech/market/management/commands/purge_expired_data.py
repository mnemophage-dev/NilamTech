from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.utils import timezone

from market.models import AdminInvite, SMSLog


class Command(BaseCommand):
    help = ("Delete data past its retention: SMS/message records older than SMS_RETENTION_DAYS, "
            "unused admin invites past expiry, and expired sessions. Safe to run daily.")

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="report what would be deleted, delete nothing")

    def handle(self, *args, dry_run, **opts):
        now = timezone.now()
        cutoff = now - timedelta(days=settings.SMS_RETENTION_DAYS)
        sms = SMSLog.objects.filter(sent_at__lt=cutoff)
        invites = AdminInvite.objects.filter(used_at__isnull=True, expires_at__lte=now)
        sessions = Session.objects.filter(expire_date__lte=now)
        counts = [("SMS/message logs", sms.count()), ("unused expired admin invites", invites.count()),
                  ("expired sessions", sessions.count())]
        for name, n in counts:
            self.stdout.write(f"{'Would delete' if dry_run else 'Deleting'} {n} {name}")
        if dry_run:
            return
        sms.delete()
        invites.delete()
        sessions.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Retention cleanup done (messages kept for {settings.SMS_RETENTION_DAYS} days)."))
