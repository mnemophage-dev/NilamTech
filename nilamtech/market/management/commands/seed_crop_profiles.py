from django.core.management.base import BaseCommand

from market.crop_profiles import load_profiles


class Command(BaseCommand):
    help = ("Load sowing windows and soil suitability (market/crop_profiles.py) into the database. "
            "Crops that already have rows are left alone unless --overwrite is given.")

    def add_arguments(self, parser):
        parser.add_argument("--overwrite", action="store_true",
                            help="replace existing rows (this discards edits made in /admin/)")

    def handle(self, *args, overwrite, **opts):
        loaded, kept = load_profiles(overwrite=overwrite, out=self.stdout.write)
        self.stdout.write(self.style.SUCCESS(f"profiles loaded for {loaded} crops; {kept} left as they were"))
