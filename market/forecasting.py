"""ARIMA forecasting of monthly crop price + market arrivals (statsmodels).

Pure pandas/statsmodels - no Django imports, so it runs both from the standalone
script (scripts/forecast_arima.py) and from the Django management command.

Series are forecast per crop for every district that has enough history, plus a Tamil Nadu-wide
series (all districts combined) used as the fallback for districts without their own forecast.

Method per series and per metric:
  1. Build a regular monthly series (short gaps interpolated, longest clean tail kept)
  2. Choose d with the ADF test (max 2)
  3. Grid-search p, q in 0..3 by AIC
  4. Forecast `horizon` months with an 80% interval
  5. Backtest: re-select + fit on all but the last 6 months, report MAPE on those 6
"""
import math
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.stattools import adfuller

# metric name -> column in the cleaned data
METRICS = {
    "modal_price": "modal_price_rs_per_quintal",   # Rs/quintal - main demand signal
    "arrival_qty": "arrival_qty_mt",               # tonnes arriving in mandis
}


STATE_WIDE = ""      # "area" key of the Tamil Nadu-wide series (the same convention as the DB columns)


@dataclass
class ForecastResult:
    commodity: str
    area: str                           # district name, or STATE_WIDE
    metric: str
    order: tuple
    aic: float
    backtest_mape: float | None
    frame: pd.DataFrame                 # index: month start; cols: forecast, lower, upper
    history: pd.Series = field(repr=False, default=None)


def to_monthly(df: pd.DataFrame, value_col: str, date_col: str = "month",
               max_gap: int = 2) -> pd.Series:
    """Regular month-start series. Gaps of <= max_gap months are linearly interpolated;
    if longer gaps remain, only the most recent unbroken stretch is kept."""
    s = df.set_index(pd.to_datetime(df[date_col]))[value_col].astype(float).sort_index()
    s = s[~s.index.duplicated(keep="last")].asfreq("MS")
    s = s.interpolate(method="time", limit=max_gap, limit_area="inside")
    if s.isna().any():
        s = s.loc[s.index > s[s.isna()].index.max()]
    return s


def _trend(order: tuple) -> str:
    return "c" if order[1] == 0 else "n"


def _choose_d(y: pd.Series, max_d: int = 2) -> int:
    d, s = 0, y
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")          # statsmodels FutureWarning about adfuller's return type
        while d < max_d and len(s) > 12 and adfuller(s, autolag="AIC")[1] > 0.05:
            s = s.diff().dropna()
            d += 1
    return d


def fit_best_arima(y: pd.Series, max_p: int = 3, max_q: int = 3):
    """Return (fitted_result, (p, d, q)) with the lowest AIC."""
    d = _choose_d(y)
    best = None
    for p in range(max_p + 1):
        for q in range(max_q + 1):
            order = (p, d, q)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    res = ARIMA(y, order=order, trend=_trend(order)).fit()
            except Exception:
                continue
            if np.isfinite(res.aic) and (best is None or res.aic < best[0].aic):
                best = (res, order)
    if best is None:
        raise ValueError("No ARIMA order could be fitted")
    return best


def backtest_mape(y: pd.Series, holdout: int = 6) -> float | None:
    if len(y) < holdout + 24:
        return None
    train, test = y.iloc[:-holdout], y.iloc[-holdout:]
    try:
        res, _ = fit_best_arima(train)
        pred = res.forecast(holdout).to_numpy()
    except Exception:
        return None
    actual = test.to_numpy()
    mask = actual != 0
    if not mask.any():
        return None
    return float(np.mean(np.abs((actual[mask] - pred[mask]) / actual[mask])) * 100)


def forecast_series(y: pd.Series, steps: int, alpha: float = 0.2):
    res, order = fit_best_arima(y)
    fc = res.get_forecast(steps)
    ci = fc.conf_int(alpha=alpha)
    frame = pd.DataFrame({
        "forecast": fc.predicted_mean,
        "lower": ci.iloc[:, 0],
        "upper": ci.iloc[:, 1],
    }).clip(lower=0)
    return frame, order, float(res.aic)


def months_between(later: pd.Timestamp, earlier: pd.Timestamp) -> int:
    return (later.year - earlier.year) * 12 + later.month - earlier.month


def aggregate_state(df: pd.DataFrame) -> pd.DataFrame:
    """Combine districts into one Tamil Nadu-wide row per crop and month:
    arrivals are added up, price is the arrival-weighted average (AgMarknet's own definition).
    Note: if the set of reporting districts changes over time, the combined series can shift a little."""
    pc, ac = METRICS["modal_price"], METRICS["arrival_qty"]
    d = df.assign(_w=df[pc] * df[ac])
    g = d.groupby(["commodity", "month"], as_index=False).agg(_w=("_w", "sum"), **{ac: (ac, "sum")})
    g[pc] = g["_w"] / g[ac]
    return g.drop(columns="_w")


def _fit_job(job):
    """Runs in a worker process: forecast one series. job = (key, series, steps)."""
    key, y, steps = job
    try:
        frame, order, aic = forecast_series(y, steps=steps)
        return key, frame, order, aic, backtest_mape(y), y, None
    except Exception as exc:                                     # one bad series must not stop the run
        return key, None, None, None, None, y, str(exc)


def forecast_all(df: pd.DataFrame, horizon: int = 12, min_obs: int = 36, max_stale_months: int = 3,
                 max_gap: int = 2, workers: int = 1, district_arrivals: bool = False, log=print):
    """Forecast every eligible (crop, area) series. df columns: commodity, district, month, plus the
    METRICS columns. Returns (results, skipped{label: reason}, dataset_end).

    A series is skipped if it has fewer than `min_obs` usable months, or its latest observation is more
    than `max_stale_months` before the end of the dataset (e.g. a market that stopped reporting).
    Price is forecast for every area; arrivals only for the Tamil Nadu-wide series unless
    `district_arrivals` is set (arrivals are not used for recommendations, and this halves the run time)."""
    df = df.copy()
    df["month"] = pd.to_datetime(df["month"])
    dataset_end = df["month"].max()

    state = aggregate_state(df)
    groups = [(c, STATE_WIDE, g) for c, g in state.groupby("commodity")]
    groups += [(c, d, g) for (c, d), g in df.groupby(["commodity", "district"])]

    jobs, skipped = [], {}
    for commodity, area, g in groups:
        label = commodity if area == STATE_WIDE else f"{commodity} / {area}"
        price = to_monthly(g, METRICS["modal_price"], max_gap=max_gap)
        stale = months_between(dataset_end, price.index[-1]) if len(price) else 999
        if len(price) < min_obs:
            skipped[label] = f"only {len(price)} usable consecutive months (need {min_obs})"
            continue
        if stale > max_stale_months:
            skipped[label] = f"no data for the last {stale} months"
            continue
        for metric, col in METRICS.items():
            if metric == "arrival_qty" and area != STATE_WIDE and not district_arrivals:
                continue
            jobs.append(((commodity, area, metric), to_monthly(g, col, max_gap=max_gap), horizon + stale))

    log(f"{len(jobs)} series to fit ({sum(1 for j in jobs if j[0][1] == STATE_WIDE)} Tamil Nadu-wide), "
        f"{workers} worker(s)...")
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(_fit_job, jobs, chunksize=2))
    else:
        outcomes = [_fit_job(j) for j in jobs]

    results = []
    for (commodity, area, metric), frame, order, aic, mape, y, err in outcomes:
        label = commodity if area == STATE_WIDE else f"{commodity} / {area}"
        if err:
            skipped[f"{label} [{metric}]"] = f"fit failed: {err}"
            continue
        results.append(ForecastResult(commodity, area, metric, order, aic, mape, frame, y))
    results.sort(key=lambda r: (r.commodity, r.area, r.metric))
    return results, skipped, dataset_end


def build_recommendations(results: list[ForecastResult], growth_days: dict, dataset_end: pd.Timestamp,
                          seasons: dict | None = None, lookback_months: int = 12,
                          min_gain_pct: float = 5.0, lookahead: int = 3) -> list[dict]:
    """For every (crop, area) price forecast: which sowing month in the next few months gives the best
    price at harvest, counting only months in which the crop is actually sown?

    candidate sow months = the `lookahead` months starting 2 months after the last month of data
                           (the first forecast month is the current month, so farmers get notice)
                           that fall inside one of the crop's sowing windows
    harvest month        = sow month + ceil(avg_growth_days / 30)
    expected price       = forecast modal price in the harvest month (with its 80% interval)
    baseline             = average actual price in the same calendar month over recent years when
                           enough history exists (seasonal baseline), else the last `lookback_months`
    gain %               = expected price vs the baseline

    seasons: {commodity: {month_number: season_name}}. A crop missing from `seasons` may be sown in any
    month. Every crop whose best candidate gains >= min_gain_pct is returned, ranked by gain within its
    area; showing only the top few is left to the website / SMS.

    A statewide arrival forecast is used as a supply signal: arrivals_change_pct compares forecast
    arrivals at harvest with recent average arrivals (None when no arrival forecast is available).
    """
    recs = []
    first_sow = pd.Timestamp(dataset_end).to_period("M").to_timestamp() + pd.DateOffset(months=2)
    arrivals = {r.commodity: r for r in results
                if r.metric == "arrival_qty" and r.area == STATE_WIDE}
    for r in results:
        if r.metric != "modal_price":
            continue
        days = growth_days.get(r.commodity)
        if not days:
            continue
        windows = (seasons or {}).get(r.commodity)
        hist = r.history.dropna()
        fallback = float(hist.iloc[-lookback_months:].mean()) if len(hist) else 0.0
        if not fallback:
            continue
        arr = arrivals.get(r.commodity)
        arr_base = float(arr.history.dropna().iloc[-lookback_months:].mean()) if (arr is not None and len(arr.history.dropna())) else 0.0
        best = None
        for k in range(lookahead):
            sow = first_sow + pd.DateOffset(months=k)
            if windows is not None and sow.month not in windows:
                continue
            harvest = sow + pd.DateOffset(months=math.ceil(days / 30))
            if harvest not in r.frame.index:
                continue
            expected = float(r.frame.loc[harvest, "forecast"])
            low = float(r.frame.loc[harvest, "lower"])
            high = float(r.frame.loc[harvest, "upper"])
            # Seasonal baseline: same calendar month in recent years (last 3 years), else 12-month mean.
            same_month = hist[hist.index.month == harvest.month].iloc[-3:]
            baseline = float(same_month.mean()) if len(same_month) >= 2 else fallback
            if not baseline:
                continue
            gain = (expected / baseline - 1) * 100
            if best is None or gain > best["gain_pct"]:
                change = None
                if arr is not None and arr_base and harvest in arr.frame.index:
                    change = round((float(arr.frame.loc[harvest, "forecast"]) / arr_base - 1) * 100, 1)
                best = {"commodity": r.commodity, "area": r.area,
                        "season": (windows or {}).get(sow.month, ""),
                        "sow_month": sow.date(), "harvest_month": harvest.date(),
                        "expected_price": round(expected, 2), "baseline_price": round(baseline, 2),
                        "gain_pct": round(gain, 1), "price_low": round(low, 2),
                        "price_high": round(high, 2), "arrivals_change_pct": change}
        if best and best["gain_pct"] >= min_gain_pct:
            recs.append(best)

    recs.sort(key=lambda x: (x["area"], -x["gain_pct"]))
    counter = {}
    for rec in recs:
        counter[rec["area"]] = counter.get(rec["area"], 0) + 1
        rec["rank"] = counter[rec["area"]]
    return recs
