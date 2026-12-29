"""Which recommendations to show a visitor or text a farmer, for a district and a soil type.

Forecasts exist per district where AgMarknet history is long enough, plus a Tamil Nadu-wide fallback.
A district without its own forecast therefore gets the Tamil Nadu-wide picks (and is told so).
"""
from .models import CropSoil, Forecast, Recommendation

STATE_WIDE = ""
STATE_LABEL = "All Tamil Nadu"
PAGE_PICKS = 5       # rows on the website
SMS_PICKS = 3        # crops in one SMS


def area_for(run, district: str) -> str:
    """The area whose forecasts we use for `district`: the district itself if it has any, else Tamil Nadu-wide."""
    if district and Forecast.objects.filter(run=run, district=district).exists():
        return district
    return STATE_WIDE


def districts_with_forecasts(run) -> set:
    return set(Forecast.objects.filter(run=run).exclude(district="").values_list("district", flat=True).distinct())


def soil_fit(crop_id, soil: str, fits: dict):
    """'best' / 'suitable' / 'poor' for the soil; None if the soil is unknown or the crop has no soil data."""
    if not soil or soil == "unsure":
        return None
    rows = fits.get(crop_id)
    if not rows:
        return None
    return rows.get(soil, "poor")


def picks_for(run, district: str = "", soil: str = "", limit: int = PAGE_PICKS, crop_ids=None):
    """Returns (picks, area_used). Each pick: {rec, mape, bar, fit}. Crops that are poorly suited to the
    soil are left out; crops with no soil data are kept. `crop_ids`, if given, limits to those crops."""
    if not run:
        return [], STATE_WIDE
    area = area_for(run, district)
    recs = list(Recommendation.objects.filter(run=run, district=area).select_related("crop").order_by("rank"))
    if crop_ids:
        recs = [r for r in recs if r.crop_id in crop_ids]

    fits = {}
    for cs in CropSoil.objects.filter(crop_id__in=[r.crop_id for r in recs]):
        fits.setdefault(cs.crop_id, {})[cs.soil] = cs.fit

    picks = []
    for r in recs:
        fit = soil_fit(r.crop_id, soil, fits)
        if fit == "poor":
            continue
        picks.append({"rec": r, "fit": fit})
    picks = picks[:limit]

    mape = dict(Forecast.objects.filter(run=run, district=area, metric=Forecast.Metric.PRICE,
                                        crop_id__in=[p["rec"].crop_id for p in picks])
                .values_list("crop_id", "backtest_mape"))
    top = max((p["rec"].gain_pct for p in picks), default=0) or 1
    for p in picks:
        p["mape"] = mape.get(p["rec"].crop_id)
        p["bar"] = round(p["rec"].gain_pct / top * 100)
    return picks, area
