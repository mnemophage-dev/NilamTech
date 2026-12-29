from decimal import Decimal

import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from market.crop_profiles import load_profiles
from market.districts import canonical
from market.growth_data import CROP_INFO, GROWTH_DATA_SOURCE
from market.models import Crop, MarketRecord

COLUMNS = {"commodity", "district", "month", "arrival_qty_mt", "modal_price_rs_per_quintal", "avg_growth_days"}


class Command(BaseCommand):
    help = ("Load the cleaned district-level CSV (scripts/clean_data.py output). Safe to re-run: existing "
            "crop+district+month rows are updated, new ones added. Also loads sowing/soil profiles for new crops.")

    def add_arguments(self, parser):
        parser.add_argument("csv_path", nargs="?", default="data/clean/tn_district_clean.csv")

    @transaction.atomic
    def handle(self, *args, csv_path, **opts):
        try:
            df = pd.read_csv(csv_path, parse_dates=["month"])
        except FileNotFoundError:
            raise CommandError(f"{csv_path} not found - run scripts/clean_data.py first")
        if not COLUMNS <= set(df.columns):
            raise CommandError(f"{csv_path} is missing columns {sorted(COLUMNS - set(df.columns))}. "
                               f"Expected: {sorted(COLUMNS)}")
        df["district"] = df["district"].map(canonical)
        if (df["district"] == "").any():
            raise CommandError("Unrecognised district names in the CSV - add spellings to market/districts.py")

        crops = {}
        for name, g in df.groupby("commodity"):
            _, en, ta = CROP_INFO.get(name, (None, name, ""))
            crops[name], _ = Crop.objects.update_or_create(name=name, defaults={
                "display_name": en,
                "display_name_ta": ta,
                "avg_growth_days": int(g["avg_growth_days"].iloc[0]),
                "growth_data_source": GROWTH_DATA_SOURCE,
            })

        records = [
            MarketRecord(
                crop=crops[r.commodity], district=r.district, month=r.month.date(),
                arrival_qty_mt=Decimal(str(round(r.arrival_qty_mt, 2))),
                modal_price=Decimal(str(round(r.modal_price_rs_per_quintal, 2))),
            )
            for r in df.itertuples()
        ]
        MarketRecord.objects.bulk_create(
            records, batch_size=2000, update_conflicts=True, unique_fields=["crop", "district", "month"],
            update_fields=["arrival_qty_mt", "modal_price"],
        )
        loaded, kept = load_profiles(out=self.stdout.write)
        self.stdout.write(self.style.SUCCESS(
            f"{len(crops)} crops, {df['district'].nunique()} districts, {len(records)} monthly records loaded; "
            f"sowing/soil profiles added for {loaded} crops ({kept} already had them)"))
