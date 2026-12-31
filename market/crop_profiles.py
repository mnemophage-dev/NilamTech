"""Sowing windows and soil suitability per crop - loaded into the CropSeason and CropSoil tables.

Source: sowing windows, season names (Kuruvai, Samba, Thaladi, Aadi/Purattasi pattam, etc.) and
soil suitability follow the TNAU Crop Production Guide (agritech.tnau.ac.in) and ICAR
package-of-practices for Tamil Nadu, simplified to month-level windows. They are approximate:
local rainfall, irrigation and variety shift the exact sowing window. Confirm against the current
TNAU guide before relying on them, and edit this file or the rows in /admin/ as needed.

Format per crop (key = the AgMarknet commodity name, as in growth_data.CROP_INFO):
    "seasons": [(season name, first sowing month, last sowing month), ...]    months are 1-12
               a window may wrap the year end, e.g. ("Navarai", 12, 1) = December to January
    "best":     soils where the crop does best
    "suitable": soils where it still does reasonably well
Soils not listed are treated as poorly suited. Soil keys: red, black, alluvial, sandy, clay, laterite.
A crop with no entry here is allowed to be sown in any month and fits any soil.
"""

_MAIZE = {
    "seasons": [("Kharif", 6, 8), ("Rabi", 9, 11), ("Summer", 1, 2)],
    "best": ["red", "alluvial"], "suitable": ["black", "clay", "sandy"],
}
_CUMBU = {
    "seasons": [("Kharif", 7, 8), ("Rabi", 9, 10), ("Summer", 1, 2)],
    "best": ["sandy", "red"], "suitable": ["black", "alluvial", "laterite"],
}

PROFILES = {
    "Paddy(Common)": {
        "seasons": [("Kuruvai", 6, 7), ("Samba", 8, 9), ("Thaladi", 9, 10), ("Navarai (summer)", 12, 1)],
        "best": ["alluvial", "clay"], "suitable": ["black", "red"],
    },
    "Paddy(Basmati)": {
        "seasons": [("Samba", 8, 9)],
        "best": ["alluvial", "clay"], "suitable": ["black"],
    },
    "Maize": _MAIZE,
    "Sweet Corn": _MAIZE,
    "Ragi(Finger Millet)": {
        "seasons": [("Aadi (rainfed)", 6, 7), ("Purattasi", 8, 9), ("Margazhi-Thai (irrigated)", 12, 2)],
        "best": ["red"], "suitable": ["sandy", "laterite", "alluvial"],
    },
    "Bajra(Pearl Millet/Cumbu)": _CUMBU,
    "Hybrid Cumbu": _CUMBU,
    "T.V. Cumbu": _CUMBU,
    "Jowar(Sorghum)": {
        "seasons": [("Kharif", 6, 7), ("Rabi", 9, 10), ("Summer", 2, 3)],
        "best": ["black"], "suitable": ["red", "alluvial", "clay"],
    },
    "Kodo Millet(Varagu)": {
        "seasons": [("Kharif", 6, 8)],
        "best": ["red", "sandy"], "suitable": ["laterite"],
    },
    "Thinai(Italian Millet)": {
        "seasons": [("Kharif", 6, 8), ("Rabi", 9, 10)],
        "best": ["red", "sandy"], "suitable": ["laterite", "alluvial", "black"],
    },
    "Black Gram(Urd Beans)(Whole)": {
        "seasons": [("Kharif", 6, 7), ("Rabi", 9, 10), ("Rice-fallow / summer", 1, 3)],
        "best": ["black", "clay", "alluvial"], "suitable": ["red"],
    },
    "Green Gram(Moong)(Whole)": {
        "seasons": [("Kharif", 6, 7), ("Rabi", 9, 10), ("Rice-fallow / summer", 1, 3)],
        "best": ["alluvial", "red"], "suitable": ["black", "sandy"],
    },
    "Red gram/Arhar/Tur(whole)": {
        "seasons": [("Aadi", 6, 8), ("Purattasi", 9, 10)],
        "best": ["red", "black"], "suitable": ["alluvial", "sandy"],
    },
    "Cowpea(Lobia/Karamani)": {
        "seasons": [("Kharif", 6, 8), ("Rabi", 9, 10), ("Summer", 1, 3)],
        "best": ["red", "sandy"], "suitable": ["black", "alluvial", "laterite"],
    },
    "Kulthi(Horse Gram)": {
        "seasons": [("Rabi", 9, 11)],
        "best": ["red", "sandy"], "suitable": ["laterite", "black"],
    },
}

PROFILE_SOURCE = "Approximate - verify against the TNAU Crop Production Guide"


def month_in_window(month: int, start: int, end: int) -> bool:
    """True if `month` (1-12) lies in start..end, where the window may wrap the year end."""
    return start <= month <= end if start <= end else (month >= start or month <= end)


def season_months(commodity: str):
    """{month number: season name} for a crop straight from PROFILES, or None if it has no profile."""
    prof = PROFILES.get(commodity)
    if not prof:
        return None
    out = {}
    for name, a, b in prof["seasons"]:
        for m in range(1, 13):
            if month_in_window(m, a, b):
                out.setdefault(m, name)
    return out


def load_profiles(overwrite: bool = False, out=print) -> tuple[int, int]:
    """Create CropSeason / CropSoil rows for every Crop that has a profile.
    A crop that already has rows is left alone (so edits made in /admin/ survive) unless overwrite=True.
    Returns (crops loaded, crops left alone)."""
    from market.models import Crop, CropSeason, CropSoil

    done = kept = 0
    for crop in Crop.objects.filter(name__in=PROFILES):
        prof = PROFILES[crop.name]
        if not overwrite and (crop.seasons.exists() or crop.soils.exists()):
            kept += 1
            continue
        crop.seasons.all().delete()
        crop.soils.all().delete()
        CropSeason.objects.bulk_create([
            CropSeason(crop=crop, name=n, sow_start_month=a, sow_end_month=b) for n, a, b in prof["seasons"]])
        CropSoil.objects.bulk_create(
            [CropSoil(crop=crop, soil=s, fit=CropSoil.Fit.BEST) for s in prof["best"]]
            + [CropSoil(crop=crop, soil=s, fit=CropSoil.Fit.SUITABLE) for s in prof["suitable"]])
        done += 1
    missing = set(Crop.objects.values_list("name", flat=True)) - set(PROFILES)
    if missing:
        out(f"No sowing/soil profile for: {sorted(missing)} (they may be sown in any month, any soil)")
    return done, kept
