#!/usr/bin/env python3
"""Clean AgMarknet 'All Type of Report (All Grades)' exports that include a District column.

What it does (and reports at the end):
  * skips the title row, uses the real header row, drops the footer 'Note:' rows
  * accepts several files at once (e.g. a Cereals export and a Pulses export) and merges them
  * normalises district spellings (Kannyiakumari -> Kanyakumari ...) using market/districts.py
  * drops the CURRENT, still-incomplete calendar month (a half-month of arrivals would look like a crash)
  * drops rows with missing/zero price or arrivals, and duplicate (commodity, district, month) rows
  * drops isolated price glitches: a month whose price is less than half or more than double the
    median of the months around it (e.g. a unit slip). The model then treats it as a gap
  * keeps only commodities listed in market/growth_data.py (processed dals, vegetables etc. are skipped)
  * adds avg_growth_days per crop
Every dropped row is written to <output folder>/dropped_rows.csv so nothing disappears silently.
"""
import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from market.districts import canonical  # noqa: E402
from market.growth_data import GROWTH_DAYS  # noqa: E402

RAW_COLUMNS = ["state", "district", "group", "commodity", "month", "msp", "arrival_qty",
               "arrival_unit", "min_price", "modal_price", "max_price", "price_unit"]


def read_one(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, header=1, dtype=str)
    if len(df.columns) != len(RAW_COLUMNS) or df.columns[1].strip() != "District" or df.columns[3].strip() != "Commodity":
        sys.exit(f"{path.name}: unexpected layout. Expected the AgMarknet 'All Type of Report' export with a "
                 "District column (State/UT, District, Commodity Group, Commodity, Month, MSP, Arrival ...).")
    df.columns = RAW_COLUMNS
    df["source_file"] = path.name
    # real data rows have 'Month-YYYY'; the footer 'Note:' rows do not
    return df[df["month"].str.match(r"^[A-Za-z]+-\d{4}$", na=False)].copy()


def flag_glitches(prices: pd.Series) -> pd.Series:
    """True where a price is < 0.5x or > 2x the median of the (up to) 5 months around it."""
    med = prices.rolling(5, center=True, min_periods=3).median()
    ratio = prices / med
    return (ratio < 0.5) | (ratio > 2.0)


def clean(paths: list[Path], keep_current_month: bool = False, strict: bool = False):
    raw = pd.concat([read_one(p) for p in paths], ignore_index=True)
    dropped = []                                   # (reason, frame)

    def drop(mask, reason):
        nonlocal raw
        if mask.any():
            dropped.append((reason, raw[mask].assign(reason=reason)))
        raw = raw[~mask]

    raw["state"] = raw["state"].str.strip()
    drop(raw["state"] != "Tamil Nadu", "not Tamil Nadu")

    raw["district_raw"] = raw["district"].str.strip()
    raw["district"] = raw["district_raw"].map(canonical)
    unknown = sorted(raw.loc[raw["district"] == "", "district_raw"].unique())
    if unknown:
        sys.exit(f"Unrecognised district names: {unknown}\nAdd them to ALIASES in market/districts.py and re-run.")

    raw["commodity"] = raw["commodity"].str.strip()
    raw["month"] = pd.to_datetime(raw["month"], format="%B-%Y")
    raw["arrival_qty_mt"] = pd.to_numeric(raw["arrival_qty"], errors="coerce")
    raw["modal_price_rs_per_quintal"] = pd.to_numeric(raw["modal_price"], errors="coerce")

    unlisted = sorted(set(raw["commodity"]) - set(GROWTH_DAYS))
    if unlisted and strict:
        sys.exit(f"No growth-days entry for: {unlisted} - add them to market/growth_data.py")
    drop(~raw["commodity"].isin(GROWTH_DAYS), "commodity not in growth_data.py")

    if not keep_current_month:
        drop(raw["month"] >= pd.Timestamp(date.today().replace(day=1)), "current month is still incomplete")
    drop(raw["arrival_qty_mt"].isna() | raw["modal_price_rs_per_quintal"].isna()
         | (raw["arrival_qty_mt"] <= 0) | (raw["modal_price_rs_per_quintal"] <= 0), "missing or zero price/arrivals")
    drop(raw.duplicated(["commodity", "district", "month"], keep="last"), "duplicate commodity+district+month")

    raw = raw.sort_values(["commodity", "district", "month"])
    glitch = raw.groupby(["commodity", "district"])["modal_price_rs_per_quintal"].transform(flag_glitches).astype(bool)
    drop(glitch, "isolated price glitch (<0.5x or >2x of neighbouring months)")

    out = raw[["commodity", "district", "month", "arrival_qty_mt", "modal_price_rs_per_quintal"]].copy()
    out["avg_growth_days"] = out["commodity"].map(GROWTH_DAYS).astype(int)
    out = out.sort_values(["commodity", "district", "month"]).reset_index(drop=True)
    dropped_df = pd.concat([d for _, d in dropped], ignore_index=True) if dropped else pd.DataFrame()
    return out, dropped_df, unlisted


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, nargs="+",
                    help="raw AgMarknet CSV file(s); default: every *.csv in data/raw/")
    ap.add_argument("--output", type=Path, default=ROOT / "data/clean/tn_district_clean.csv")
    ap.add_argument("--keep-current-month", action="store_true", help="do not drop the incomplete current month")
    ap.add_argument("--strict", action="store_true", help="stop if a commodity has no growth_data.py entry")
    args = ap.parse_args()

    files = args.input or sorted((ROOT / "data/raw").glob("*.csv"))
    if not files:
        sys.exit("No input files: put AgMarknet exports in data/raw/ or pass --input")
    print("Reading:", ", ".join(Path(f).name for f in files))

    result, dropped, unlisted = clean([Path(f) for f in files], args.keep_current_month, args.strict)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.output, index=False, date_format="%Y-%m-%d")
    print(f"\nWrote {len(result)} rows -> {args.output}")

    if len(dropped):
        keep_cols = ["reason", "source_file", "district_raw", "commodity", "month", "arrival_qty", "modal_price"]
        report = args.output.parent / "dropped_rows.csv"
        dropped[[c for c in keep_cols if c in dropped.columns]].to_csv(report, index=False)
        print(f"\nDropped {len(dropped)} rows (details: {report}):")
        print(dropped["reason"].value_counts().to_string())
    if unlisted:
        print(f"\nSkipped commodities with no entry in market/growth_data.py: {unlisted}")

    print("\nPer crop:")
    g = result.groupby("commodity").agg(districts=("district", "nunique"), rows=("month", "size"),
                                        first=("month", "min"), last=("month", "max"))
    g["first"], g["last"] = g["first"].dt.strftime("%Y-%m"), g["last"].dt.strftime("%Y-%m")
    print(g.to_string())
