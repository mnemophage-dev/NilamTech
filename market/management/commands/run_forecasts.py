import os

import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from market.alerts import alert_on_failure
from market.crop_profiles import month_in_window
from market.forecasting import METRICS, STATE_WIDE, build_recommendations, forecast_all
from market.models import Crop, Forecast, ForecastRun, MarketRecord, Recommendation


def _season_map(crop):
    """{month: season name} from the crop's CropSeason rows, or None if it has none (= sow any month)."""
    rows = list(crop.seasons.all())
    if not rows:
        return None
    out = {}
    for s in rows:
        for m in range(1, 13):
            if month_in_window(m, s.sow_start_month, s.sow_end_month):
                out.setdefault(m, s.name)
    return out


class Command(BaseCommand):
    help = ("Fit ARIMA models on the stored history (per district where there is enough data, plus a "
            "Tamil Nadu-wide fallback), save forecasts and sowing recommendations.")

    def add_arguments(self, parser):
        parser.add_argument("--horizon", type=int, default=12)
        parser.add_argument("--min-obs", type=int, default=36)
        parser.add_argument("--max-stale-months", type=int, default=3)
        parser.add_argument("--max-gap", type=int, default=2,
                            help="longest run of missing months to interpolate")
        parser.add_argument("--min-gain-pct", type=float, default=5.0)
        parser.add_argument("--sow-lookahead", type=int, default=3,
                            help="how many months ahead to look for a good sowing month")
        parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 6),
                            help="parallel processes for model fitting (1 = one at a time)")
        parser.add_argument("--district-arrivals", action="store_true",
                            help="also forecast arrivals for every district (slower; not used for advice)")

    def handle(self, *args, **o):
        with alert_on_failure("run_forecasts"):
            self._handle(*args, **o)

    def _handle(self, *args, **o):
        rows = MarketRecord.objects.exclude(district="").values(
            "crop__name", "district", "month", "arrival_qty_mt", "modal_price")
        df = pd.DataFrame.from_records(rows)
        if df.empty:
            raise CommandError("No district market data - run import_market_data first")
        df = df.rename(columns={
            "crop__name": "commodity",
            "arrival_qty_mt": METRICS["arrival_qty"],
            "modal_price": METRICS["modal_price"],
        })
        for col in METRICS.values():
            df[col] = df[col].astype(float)

        results, skipped, dataset_end = forecast_all(
            df, o["horizon"], o["min_obs"], o["max_stale_months"], o["max_gap"],
            workers=o["workers"], district_arrivals=o["district_arrivals"], log=self.stdout.write)
        if not results:
            raise CommandError(f"Nothing could be forecast. Skipped: {skipped}")

        crops = {c.name: c for c in Crop.objects.prefetch_related("seasons")}
        growth = {name: c.avg_growth_days for name, c in crops.items()}
        seasons = {name: m for name, c in crops.items() if (m := _season_map(c)) is not None}
        recs = build_recommendations(results, growth, dataset_end, seasons,
                                     min_gain_pct=o["min_gain_pct"], lookahead=o["sow_lookahead"])

        with transaction.atomic():
            run = ForecastRun.objects.create(
                data_through=dataset_end.date(), horizon_months=o["horizon"], skipped=skipped)
            points = []
            for r in results:
                for month, row in r.frame.iterrows():
                    points.append(Forecast(
                        run=run, crop=crops[r.commodity], district=r.area, metric=r.metric,
                        target_month=month.date(), value=float(row["forecast"]),
                        lower=float(row["lower"]), upper=float(row["upper"]),
                        arima_order=str(r.order), aic=r.aic, backtest_mape=r.backtest_mape))
            Forecast.objects.bulk_create(points, batch_size=1000)
            Recommendation.objects.bulk_create([
                Recommendation(run=run, crop=crops[x["commodity"]], district=x["area"], rank=x["rank"],
                               season=x["season"], sow_month=x["sow_month"], harvest_month=x["harvest_month"],
                               expected_price=x["expected_price"], baseline_price=x["baseline_price"],
                               gain_pct=x["gain_pct"], price_low=x.get("price_low"),
                               price_high=x.get("price_high"),
                               arrivals_change_pct=x.get("arrivals_change_pct"))
                for x in recs], batch_size=1000)
            Crop.objects.update(is_forecastable=False)
            Crop.objects.filter(name__in={r.commodity for r in results}).update(is_forecastable=True)

        # ---- summary ----
        price = [r for r in results if r.metric == "modal_price"]
        self.stdout.write(self.style.SUCCESS(
            f"Run {run.pk}: data through {dataset_end:%b %Y}; {len(price)} price series "
            f"({sum(r.area == STATE_WIDE for r in price)} Tamil Nadu-wide, "
            f"{sum(r.area != STATE_WIDE for r in price)} district), {len(points)} forecast points, "
            f"{len(recs)} recommendations"))
        by_crop = {}
        for r in price:
            d = by_crop.setdefault(crops[r.commodity].display_name, [0, False])
            if r.area == STATE_WIDE:
                d[1] = True
            else:
                d[0] += 1
        self.stdout.write("Forecast coverage (districts with their own forecast / state-wide):")
        for name, (n, st) in sorted(by_crop.items()):
            self.stdout.write(f"  {name:28s} {n:3d} districts   state-wide: {'yes' if st else 'no'}")
        state_skips = {k: v for k, v in skipped.items() if " / " not in k}
        for name, why in state_skips.items():
            self.stdout.write(self.style.WARNING(f"not forecast (Tamil Nadu-wide) {name}: {why}"))
        n_district_skips = len(skipped) - len(state_skips)
        if n_district_skips:
            self.stdout.write(f"{n_district_skips} crop/district combinations skipped for too little or old data "
                              "(full list: Forecast runs -> skipped, in /admin/).")
