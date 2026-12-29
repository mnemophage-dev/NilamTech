"""Rule-based assistant for NilamTech.

No AI model and no conversation storage: every answer is selected by simple keyword/pattern rules from
the live database (latest forecast, crops) or fixed guidance. Anything unrecognised gets the fallback list.
Privacy: replies never include farmer names, phone numbers or other personal data, and questions are not saved.
"""
import re
from urllib.parse import urlencode

from .districts import ALIASES, TN_DISTRICTS
from .models import Crop, CropSeason, CropSoil, ForecastRun
from .picks import STATE_LABEL, picks_for

MAX_QUESTION = 500

DEFAULT_SUGGESTIONS = [
    "Best crops for my district",
    "How does NilamTech work?",
    "How do I get SMS alerts?",
    "How do I stop SMS or delete my data?",
]

SOIL_WORDS = {
    "red": ("red", "Red soil"),
    "black": ("black", "Black soil"),
    "alluvial": ("alluvial", "Alluvial (river) soil"),
    "river": ("alluvial", "Alluvial (river) soil"),
    "sandy": ("sandy", "Sandy soil"),
    "clay": ("clay", "Clay or loam"),
    "loam": ("clay", "Clay or loam"),
    "laterite": ("laterite", "Laterite soil"),
}

_PLACE_NAMES = {d.lower(): d for d in TN_DISTRICTS}
for _alias, _canonical in ALIASES.items():
    _PLACE_NAMES.setdefault(_alias.lower(), _canonical)
_PLACE_PATTERNS = [(re.compile(r"(?<![a-z])" + re.escape(name.lower()) + r"(?![a-z])"), canonical)
                   for name, canonical in sorted(_PLACE_NAMES.items(), key=lambda kv: -len(kv[0]))]


def _has(text: str, *words: str) -> bool:
    return any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words)


def _result(reply: str, intent: str, suggestions=None, links=None):
    return {"reply": reply, "intent": intent,
            "suggestions": list(DEFAULT_SUGGESTIONS if suggestions is None else suggestions),
            "links": [{"label": label, "url": url} for label, url in (links or [])]}


def welcome():
    return _result(
        "Hello! I am the NilamTech helper. I can explain how the forecasts work, find this season's crop "
        "picks for your district and soil, or tell you about SMS alerts and data deletion. I follow fixed "
        "rules (I am not an AI chatbot) and I do not save what you type.",
        "welcome",
    )


def find_district(text: str):
    for pattern, district in _PLACE_PATTERNS:
        if pattern.search(text):
            return district
    return ""


def find_soil(text: str):
    for word, (key, label) in SOIL_WORDS.items():
        if re.search(r"\b" + re.escape(word) + r"\b", text):
            return key, label
    return "", ""


def _crop_names(crop) -> list[str]:
    names = {crop.display_name, crop.name}
    for value in (crop.display_name, crop.name):
        names.add(value.split("(")[0].strip())
    return [n.lower() for n in names if len(n.strip()) >= 3]


def find_crop(text: str, crops):
    for crop in sorted(crops, key=lambda c: len(c.display_name), reverse=True):
        for name in _crop_names(crop):
            if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", text):
                return crop
    return None


def _picks_answer(text: str):
    district = find_district(text)
    soil, soil_label = find_soil(text)
    run = ForecastRun.objects.first()
    if not run:
        return _result(
            "The first forecast has not been published yet, so I cannot list crop picks. Please check back "
            "after the next monthly forecast run, or read how NilamTech works in the meantime.",
            "picks_empty",
            links=[("How it works", "/how-it-works/")],
        )
    picks, area = picks_for(run, district, soil, limit=3)
    where = area or STATE_LABEL
    lines = []
    if district and area != district:
        lines.append(f"{district} does not have enough local market history for its own forecast, so these are "
                     f"the {STATE_LABEL} picks.")
    else:
        lines.append(f"Latest forecast (mandi data through {run.data_through:%B %Y}) for {where}"
                     + (f" on {soil_label.lower()}" if soil_label else "") + ":")
    if not picks:
        lines.append(f"No crop currently meets the 5% expected-gain threshold for {where}"
                     + (f" on {soil_label.lower()}" if soil_label else "") + ". That is a normal result for some "
                     "districts, soils and months. Try clearing the soil filter or checking again after the next "
                     "monthly update.")
        suggestions = ["Best crops for my district", "How does NilamTech work?", "How do I get SMS alerts?"]
    else:
        for p in picks:
            rec = p["rec"]
            line = (f"- {rec.crop.display_name}: sow {rec.sow_month:%b %Y}, harvest around "
                    f"{rec.harvest_month:%b %Y}; expected Rs {rec.expected_price:,.0f}/quintal, "
                    f"{rec.gain_pct:+.0f}% vs the 12-month average")
            if soil_label and p["fit"]:
                line += f" ({p['fit']} fit for {soil_label.lower()})"
            lines.append(line + ".")
        lines.append("These are statistical estimates, not guarantees. Check your local mandi rate before "
                     "you decide what to plant.")
        suggestions = ["How does NilamTech work?", "How do I get SMS alerts?", "How do I stop SMS or delete my data?"]
    params = {}
    if district:
        params["district"] = district
    if soil:
        params["soil"] = soil
    url = "/?" + urlencode(params) + "#forecasts" if params else "/#forecasts"
    return _result("\n".join(lines), "picks", suggestions=suggestions, links=[("See full picks", url)])


def _crop_answer(crop, crops):
    seasons = list(crop.seasons.all())
    sowing = ", ".join(f"{s.name} ({s.label()})" for s in seasons) if seasons else "not recorded yet"
    soils = list(crop.soils.all())
    best = [s.get_soil_display() for s in soils if s.fit == CropSoil.Fit.BEST]
    suitable = [s.get_soil_display() for s in soils if s.fit == CropSoil.Fit.SUITABLE]
    soil_text = ""
    if best:
        soil_text += "Best on " + ", ".join(best).lower()
        if suitable:
            soil_text += "; also suitable on " + ", ".join(suitable).lower()
        soil_text += ". "
    others = [c.display_name for c in crops if c.pk != crop.pk][:4]
    reply = (f"{crop.display_name}: harvest in about {crop.avg_growth_days} days. Sowing windows: {sowing}. "
             + soil_text + "These growing-time and soil notes are approximate guides, not guarantees. "
             "For current price picks, ask me for the best crops for your district and soil.")
    return _result(reply, "crop", links=[("Crops we cover", "/#crops")],
                   suggestions=["Best crops for my district"] + [f"Tell me about {n}" for n in others[:2]])


def _covered_crops(crops):
    if not crops:
        return _result("No crops are listed yet. Crops appear after the first forecast run.", "crops_empty",
                       links=[("How it works", "/how-it-works/")])
    names = [c.display_name for c in crops]
    return _result("Crops we currently cover: " + ", ".join(names) + ". Ask me about any one of them for its "
                   "growing time, sowing months and soil fit.", "crops",
                   suggestions=[f"Tell me about {names[0]}", "Best crops for my district"] + DEFAULT_SUGGESTIONS[:2],
                   links=[("Crops we cover", "/#crops")])


def answer(question: str):
    """Return {reply, intent, suggestions, links} for one plain-text question. Never writes to the database."""
    text = re.sub(r"\s+", " ", question or "").strip().lower()
    if not text:
        return welcome()
    if len(text) > MAX_QUESTION:
        return _result(f"Please keep your question under {MAX_QUESTION} characters and try again.", "too_long")

    if len(text) <= 30 and (_has(text, "hi", "hello", "hey", "vanakkam", "namaskar", "namaste") or text == "good morning"):
        return welcome()
    if _has(text, "thanks", "thank", "bye", "goodbye"):
        return _result("You are welcome. Ask me again if you need anything about NilamTech forecasts, crops or "
                       "SMS alerts.", "thanks")

    # Account / privacy requests first so "stop sms" is never confused with "get sms".
    if (_has(text, "unsubscribe", "stop", "privacy", "delete", "erase", "remove")
            and _has(text, "sms", "alert", "alerts", "message", "messages", "data", "account", "number",
                     "details", "consent", "personal", "privacy", "unsubscribe", "contact", "registered")) \
            or "opt out" in text or "opt-out" in text or "delete my" in text or "stop sms" in text:
        return _result(
            "To stop SMS alerts or delete your data, contact us using the contact details in the footer of this "
            "page. Tell us your registered mobile number so we can verify the request; never send passwords or "
            "one-time codes. An Owner can then turn off SMS alerts (keeping your account) or delete your account, "
            "crop choices and SMS logs. For proof, a deletion record is kept with only the date, action and admin "
            "— no name or phone number. SMS logs are kept for 50 days after sending and then removed automatically. "
            "Other copies held by the SMS provider or hosting backups follow the data policy.",
            "privacy",
            suggestions=["How do I get SMS alerts?", "How does NilamTech work?", "What crops do you cover?"],
            links=[("Terms and disclaimers", "/terms/"), ("How it works", "/how-it-works/")],
        )

    crops = list(Crop.objects.prefetch_related("seasons", "soils").order_by("display_name"))
    crop = find_crop(text, crops)

    if _has(text, "contact", "email", "helpline", "support") or "talk to" in text or "speak to" in text \
            or "human" in text or "customer care" in text:
        return _result(
            "The contact details are in the footer of every page. This assistant is automated and cannot read "
            "or change your account. For a request about your registered number, include that number in your "
            "message to us, but never share passwords, OTPs or bank details.",
            "contact",
            links=[("Terms and disclaimers", "/terms/")],
        )

    if ("sms" in text or "alert" in text or "message" in text) and _has(
            text, "register", "registration", "sign", "subscribe", "get", "receive", "start", "how"):
        return _result(
            "To get SMS alerts, register once at /register/ with your name, mobile number, district, land and "
            "soil details. The form has three short steps and takes about two minutes. After each monthly "
            "forecast update we text the top crop picks for your district and soil, in English or Tamil. "
            "You need no app. Only register your own mobile number, and ask us to stop SMS at any time.",
            "register",
            suggestions=["How does NilamTech work?", "What crops do you cover?", "How do I stop SMS or delete my data?"],
            links=[("Register for SMS alerts", "/register/")],
        )

    if _has(text, "cover", "available", "supported", "list") and "crop" in text:
        return _covered_crops(crops)

    wants_crop_fact = crop is not None and (
        _has(text, "tell", "about", "when", "sow", "sowing", "harvest", "grow", "growing", "days", "soil", "how")
        or not _has(text, "best", "which", "what", "plant", "picks", "recommend")
    )
    if wants_crop_fact:
        return _crop_answer(crop, crops)

    if (_has(text, "best", "which", "what", "recommend", "recommendation", "picks", "pick", "top")
            and _has(text, "crop", "crops", "plant", "sow", "grow", "picks", "pick", "season")) \
            or _has(text, "picks", "recommend", "recommendation") \
            or "what should i plant" in text or "what should i sow" in text or "what should i grow" in text \
            or ("soil" in text and _has(text, "crop", "crops", "grow", "plant", "sow")):
        return _picks_answer(text)

    if _has(text, "how", "arima", "forecast", "forecasts", "predict", "prediction", "model", "accuracy",
            "reliable", "guarantee", "work", "works", "limit", "limits") or "cannot predict" in text:
        return _result(
            "NilamTech studies years of past mandi prices and arrivals from AgMarknet for Tamil Nadu. For each "
            "crop and district with enough history, it fits a statistical model called ARIMA to continue the "
            "recent price pattern forward. It matches that expected price at harvest with the crop's typical "
            "growing time and your sowing months, then keeps crops expected to be at least 5% above their "
            "12-month average. Forecasts are estimates, not guarantees: weather, policy, pests and market "
            "shocks cannot be predicted. Read the plain-words guide for details.",
            "how_it_works",
            suggestions=["Best crops for my district", "How do I get SMS alerts?", "What crops do you cover?"],
            links=[("How it works", "/how-it-works/"), ("What we cannot predict", "/how-it-works/#limits")],
        )

    return _result(
        "Sorry, I did not understand that question. I am a rule-based helper, so I work best with simple "
        "questions about NilamTech. You can ask me for the best crops for your district and soil, how the "
        "forecast works, which crops we cover, how to get SMS alerts, or how to stop SMS and delete your data.",
        "fallback",
    )
