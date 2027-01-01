from django.core.management.base import BaseCommand, CommandError

from market.alerts import alert_on_failure, post_alert
from market.models import Farmer, ForecastRun, SMSLog
from market.picks import SMS_PICKS, picks_for
from market.sms import build_message, send_sms

DONE = {"queued", "sent", "delivered", "accepted", "sending"}


class Command(BaseCommand):
    help = ("SMS the latest planting recommendations for each farmer's district and soil to opted-in "
            "farmers (once per farmer per run).")

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="print messages, send nothing")

    def handle(self, *args, dry_run, **opts):
        with alert_on_failure("send_alerts"):
            self._handle(*args, dry_run=dry_run, **opts)

    def _handle(self, *args, dry_run, **opts):
        run = ForecastRun.objects.first()
        if not run:
            raise CommandError("No forecast run yet - run run_forecasts first")
        if not run.recommendations.exists():
            self.stdout.write("Latest run has no recommendations above the threshold; nothing to send.")
            return

        already = set(SMSLog.objects.filter(run=run, status__in=DONE).values_list("farmer_id", flat=True))
        farmers = (Farmer.objects.filter(is_active=True, sms_consent=True)
                   .exclude(pk__in=already).prefetch_related("crops_of_interest"))

        sent = failed = skipped = 0
        for farmer in farmers:
            # the farmer's own district if it has forecasts (else Tamil Nadu-wide), their soil, their crops
            wanted = {c.pk for c in farmer.crops_of_interest.all()}
            picks, area = picks_for(run, farmer.district, farmer.soil_type, limit=SMS_PICKS, crop_ids=wanted)
            body = build_message(farmer, [p["rec"] for p in picks], area)
            if not body:
                skipped += 1
                continue
            if dry_run:
                self.stdout.write(f"[dry-run] {farmer}: {body}")
                continue
            try:
                sid, status = send_sms(farmer.phone, body)
                SMSLog.objects.update_or_create(farmer=farmer, run=run, defaults={
                    "body": body, "twilio_sid": sid, "status": status, "error": ""})
                sent += 1
            except Exception as exc:
                SMSLog.objects.update_or_create(farmer=farmer, run=run, defaults={
                    "body": body, "status": "failed", "error": str(exc)[:1000]})
                failed += 1
        if failed:
            post_alert("send_alerts", f"{failed} SMS send(s) failed (sent={sent}, skipped={skipped}).")
        self.stdout.write(self.style.SUCCESS(f"sent={sent} failed={failed} no-matching-crop={skipped}"))
