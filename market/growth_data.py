"""Reference data per commodity: average sowing-to-harvest days + display names.

IMPORTANT: avg_growth_days are midpoints of the typical duration ranges for Tamil Nadu
(ICAR / TNAU package-of-practices style figures), entered from general agronomic
knowledge - NOT pulled programmatically from an ICAR dataset. Verify/replace them
with the exact ICAR/TNAU figures you want to cite before going live.
Keys must match the 'Commodity' strings in the AgMarknet export.
"""

GROWTH_DATA_SOURCE = "Approx. midpoint of ICAR/TNAU typical duration range - verify"

CROP_INFO = {
    # commodity: (avg_growth_days, English display name, Tamil display name)
    "Bajra(Pearl Millet/Cumbu)": (80, "Bajra (Cumbu)", "கம்பு"),
    "Hybrid Cumbu": (80, "Hybrid Cumbu", "கம்பு (ஒட்டு)"),
    "T.V. Cumbu": (85, "T.V. Cumbu", "கம்பு"),
    "Jowar(Sorghum)": (105, "Jowar (Sorghum)", "சோளம்"),
    "Kodo Millet(Varagu)": (95, "Kodo Millet (Varagu)", "வரகு"),
    "Maize": (100, "Maize", "மக்காச்சோளம்"),
    "Paddy(Common)": (130, "Paddy (Common)", "நெல்"),
    "Paddy(Basmati)": (135, "Paddy (Basmati)", "நெல் (பாஸ்மதி)"),
    "Ragi(Finger Millet)": (110, "Ragi (Finger Millet)", "கேழ்வரகு"),
    "Sweet Corn": (75, "Sweet Corn", "இனிப்பு மக்காச்சோளம்"),
    # pulses (whole grain). Processed dals, beans and green peas are deliberately NOT listed:
    # they are not field-crop commodities we can match to a sowing calendar.
    "Black Gram(Urd Beans)(Whole)": (70, "Black Gram (Urad)", "உளுந்து"),
    "Green Gram(Moong)(Whole)": (65, "Green Gram (Moong)", "பாசிப்பயறு"),
    "Red gram/Arhar/Tur(whole)": (165, "Red Gram (Tur)", "துவரை"),
    "Cowpea(Lobia/Karamani)": (75, "Cowpea (Karamani)", "காராமணி"),
    "Kulthi(Horse Gram)": (90, "Horse Gram (Kulthi)", "கொள்ளு"),
    "Thinai(Italian Millet)": (85, "Thinai (Foxtail Millet)", "தினை"),
}

GROWTH_DAYS = {k: v[0] for k, v in CROP_INFO.items()}
