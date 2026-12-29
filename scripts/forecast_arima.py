#!/usr/bin/env python3
"""Standalone ARIMA forecast run on the cleaned CSV (no database / Django needed).

    python scripts/forecast_arima.py
    python scripts/forecast_arima.py --horizon 12 --min-obs 36
Forecasts every crop per district (where there is enough data) plus Tamil Nadu-wide.
Writes data/clean/forecasts.csv and data/clean/recommendations.csv
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from market.crop_profiles import season_months  # noqa: E402
from market.forecasting import build_recommendations, forecast_all  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, default=ROOT / "data/clean/tn_district_clean.csv")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "data/clean")
    ap.add_argument("--horizon", type=int, default=12, help="months to forecast")
    ap.add_argument("--min-obs", type=int, default=36, help="min monthly observations per crop")
    ap.add_argument("--max-stale-months", type=int, default=3)
    ap.add_argument("--max-gap", type=int, default=2, help="longest run of missing months to interpolate")
    ap.add_argument("--workers", type=int, default=1, help="parallel processes (1 = one at a time)")
    args = ap.parse_args()

    df = pd.read_csv(args.input, parse_dates=["month"])
    df = df.rename(columns={"modal_price_rs_per_quintal": "modal_price_rs_per_quintal"})
    results, skipped, dataset_end = forecast_all(df, args.horizon, args.min_obs, args.max_stale_months,
                                                 args.max_gap, workers=args.workers)

    rows = []
    for r in results:
        f = r.frame.reset_index(names="month")
        f.insert(0, "metric", r.metric)
        f.insert(0, "district", r.area or "Tamil Nadu (all)")
        f.insert(0, "commodity", r.commodity)
        f["arima_order"] = str(r.order)
        f["aic"] = r.aic
        f["backtest_mape_pct"] = r.backtest_mape
        rows.append(f)
    forecasts = pd.concat(rows, ignore_index=True)
    forecasts.to_csv(args.out_dir / "forecasts.csv", index=False, date_format="%Y-%m-%d")

    growth = df.drop_duplicates("commodity").set_index("commodity")["avg_growth_days"].to_dict()
    seasons = {c: m for c in growth if (m := season_months(c)) is not None}
    recs = pd.DataFrame(build_recommendations(results, growth, dataset_end, seasons))
    recs.to_csv(args.out_dir / "recommendations.csv", index=False)

    print("\nBacktest MAPE (last 6 months):")
    for r in results:
        m = "n/a" if r.backtest_mape is None else f"{r.backtest_mape:.1f}%"
        print(f"  {r.commodity:28s} {(r.area or 'Tamil Nadu (all)'):18s} {r.metric:12s} {m}")
    print("\nSkipped:", skipped or "none")
    print("\nRecommendations:\n", recs.to_string(index=False) if len(recs) else "none above threshold")
