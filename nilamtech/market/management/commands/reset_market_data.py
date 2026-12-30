from django.core.management.base import BaseCommand, CommandError

from market.models import (Crop, CropSeason, CropSoil, Farmer, Forecast, ForecastRun, MarketRecord,
                           Recommendation, SMSLog)


class Command(BaseCommand):
    help = ("DELETE all market data, forecasts, recommendations, sowing/soil profiles, crops and SMS logs, "
            "so you can load fresh data. Farmer registrations are KEPT unless --include-farmers is given.")

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
        parser.add_argument("--include-farmers", action="store_true", help="also delete every registered farmer")

    def handle(self, *args, yes, include_farmers, **opts):
        tables = [SMSLog, Recommendation, Forecast, ForecastRun, MarketRecord, CropSeason, CropSoil, Crop]
        if include_farmers:
            tables.append(Farmer)
        counts = {m.__name__: m.objects.count() for m in tables}
        self.stdout.write("About to delete:")
        for name, n in counts.items():
            self.stdout.write(f"  {name:15s} {n:7d}")
        if not include_farmers:
            self.stdout.write(f"Keeping {Farmer.objects.count()} farmer registrations "
                              "(their 'crops of interest' choices are cleared along with the crops).")
        if not yes and input("Type 'delete' to continue: ").strip().lower() != "delete":
            raise CommandError("Cancelled - nothing was deleted.")
        for m in tables:
            m.objects.all().delete()
        self.stdout.write(self.style.SUCCESS("Done. Now run: import_market_data, then run_forecasts."))
