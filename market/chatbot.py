"""Rule-based assistant for NilamTech.

No AI model and no conversation storage: every answer is selected by simple keyword/pattern rules from
the live database (latest forecast, crops) or fixed guidance. Replies are kept short and scannable.
Registration help covers every field and step of /register/. Questions in Tamil script are answered in
Tamil (and English keywords also work).
Privacy: replies never include farmer names, phone numbers or other personal data, and questions are not saved.
"""
import re
from urllib.parse import urlencode

from . import localize
from .districts import ALIASES, TN_DISTRICTS
from .models import Crop, CropSoil, ForecastRun
from .picks import STATE_LABEL, picks_for

MAX_QUESTION = 500

DEFAULT_SUGGESTIONS = [
    "How do I register?",
    "What is the phone number format?",
    "Which district do I choose?",
    "Best crops for my district",
    "Help",
]

TA_SUGGESTIONS = [
    "எப்படி பதிவு செய்வது?",
    "மொபைல் எண்",
    "மாவட்டம்",
    "மண்",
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

_TAMIL_RE = re.compile(r"[\u0b80-\u0bff]")

# Short, pre-written answers. Each intent has an English and a Tamil version.
MESSAGES = {
    "welcome": {
        "en": "Hello! Tell me what you need — for example \"how to register\", \"phone number\", \"district\", "
              "\"soil\", \"terms\" or \"best crops\". Type \"help\" for all topics. I follow fixed rules and "
              "do not save what you type.",
        "ta": "வணக்கம்! உங்களுக்கு என்ன உதவி வேண்டும்? \"help\" என்று டைப் செய்தால் எல்லா தலைப்புகளையும் "
              "காட்டுவேன். \"எப்படி பதிவு செய்வது\", \"மொபைல் எண்\", \"மாவட்டம்\", \"மண்\" என்று கேட்கலாம். "
              "நான் விதிகளின்படி பதிலளிப்பேன்; நீங்கள் டைப் செய்வதைச் சேமிக்க மாட்டேன்.",
    },
    "help": {
        "en": "I can help with:\n"
              "• Registration — steps, phone, district, land, soil, water, crops, terms\n"
              "• SMS alerts — how to get, change or stop them\n"
              "• Crop picks — best crops for your district and soil\n"
              "• Forecasts — how they work\n"
              "Ask a short question like \"how to register\" or \"soil\".",
        "ta": "நான் இவற்றில் உதவுவேன்:\n"
              "• பதிவு — படிகள், மொபைல் எண், மாவட்டம், நிலம், மண், நீர், பயிர்கள், விதிமுறைகள்\n"
              "• SMS விழிப்பூட்டல்கள் — பெற, மாற்ற, நிறுத்த\n"
              "• பயிர் பரிந்துரைகள் — உங்கள் மாவட்டம், மண்ணுக்கு\n"
              "• முன்னறிவிப்பு — எப்படி வேலை செய்கிறது\n"
              "\"எப்படி பதிவு செய்வது\" அல்லது \"மண்\" போன்று குறுகியதாகக் கேளுங்கள்.",
    },
    "register": {
        "en": "To get SMS alerts, register once at /register/ — free, about 2 minutes.\n"
              "1. About you — name, mobile number, SMS language.\n"
              "2. Your land — district, village (optional), land size, soil, water, crops (optional).\n"
              "3. Terms — read, tick both boxes, press Register.\n"
              "No app needed — we text a 6-digit code to confirm your number.",
        "ta": "பதிவு இலவசம்; /register/ இல் சுமார் 2 நிமிடங்களில் முடியும்.\n"
              "1. உங்களைப் பற்றி — பெயர், மொபைல் எண், SMS மொழி.\n"
              "2. உங்கள் நிலம் — மாவட்டம், கிராமம் (விருப்பம்), நில அளவு, மண், நீர், பயிர்கள் (விருப்பம்).\n"
              "3. விதிமுறைகள் — படித்து, இரண்டு பெட்டிகளையும் டிக் செய்து பதிவு செய்யவும்.\n"
              "ஆப் தேவையில்லை — உங்கள் எண்ணை உறுதிப்படுத்த 6 இலக்கக் குறியீட்டை SMS-ல் அனுப்புவோம்.",
    },
    "register_step1": {
        "en": "Step 1 — About you:\n"
              "• Your name: full name.\n"
              "• Mobile number: 10-digit Indian mobile, e.g. 98765 43210.\n"
              "• Language: English or Tamil for SMS alerts.\n"
              "Then press Next.",
        "ta": "படி 1 — உங்களைப் பற்றி:\n"
              "• பெயர்: உங்கள் முழுப் பெயர்.\n"
              "• மொபைல் எண்: 10 இலக்க இந்திய எண், எ.கா. 98765 43210.\n"
              "• மொழி: SMS விழிப்பூட்டலுக்கு ஆங்கிலம் அல்லது தமிழ்.\n"
              "பிறகு Next அழுத்தவும்.",
    },
    "register_step2": {
        "en": "Step 2 — Your land: district, village (optional), land size + unit, soil type, main water "
              "source and crops you grow (optional). Ask me about any one of these fields.",
        "ta": "படி 2 — உங்கள் நிலம்: மாவட்டம், கிராமம் (விருப்பம்), நில அளவு + அலகு, மண் வகை, முக்கிய நீர் "
              "ஆதாரம், நீங்கள் வளர்க்கும் பயிர்கள் (விருப்பம்). எந்த விவரமும் கேட்கலாம்.",
    },
    "register_step3": {
        "en": "Step 3 — Terms and consent: check your details, read the terms, tick both boxes and press "
              "Register. Ask me about \"terms\" for what the boxes mean.",
        "ta": "படி 3 — விதிமுறைகள் மற்றும் ஒப்புதல்: விவரங்களைச் சரிபார்த்து, விதிமுறைகளைப் படித்து, இரண்டு "
              "பெட்டிகளையும் டிக் செய்து Register அழுத்தவும். \"விதிமுறை\" என்று கேட்டால் விளக்கம் தருவேன்.",
    },
    "register_name": {
        "en": "Step 1 — enter your full name. It is used only for your registration record.",
        "ta": "படி 1 — உங்கள் முழுப் பெயரை உள்ளிடவும். இது பதிவுப் பதிவேட்டுக்கு மட்டுமே பயன்படும்.",
    },
    "register_phone": {
        "en": "Enter a 10-digit Indian mobile number (e.g. 98765 43210). +91 or 0 in front is fine.\n"
              "We use it only for crop SMS alerts. Never share OTPs or passwords.",
        "ta": "10 இலக்க இந்திய மொபைல் எண்ணை உள்ளிடவும் (எ.கா. 98765 43210). முன்னால் +91 அல்லது 0 "
              "இருந்தாலும் சரி.\nஇதை பயிர் SMS விழிப்பூட்டலுக்கு மட்டுமே பயன்படுத்துவோம். OTP அல்லது "
              "கடவுச்சொல்லை யாரிடமும் சொல்ல வேண்டாம்.",
    },
    "register_language": {
        "en": "Choose English or Tamil for your SMS alerts. You can also ask me in Tamil — I reply in Tamil "
              "when you type in Tamil.",
        "ta": "SMS விழிப்பூட்டல்களுக்கு ஆங்கிலம் அல்லது தமிழ் தேர்ந்தெடுக்கவும். தமிழில் டைப் செய்தால் "
              "நானும் தமிழிலேயே பதிலளிப்பேன்.",
    },
    "register_district": {
        "en": "Step 2 — choose the Tamil Nadu district where you farm. NilamTech covers Tamil Nadu only. "
              "If your district is missing, choose the nearest district you farm in.",
        "ta": "படி 2 — நீங்கள் விவசாயம் செய்யும் தமிழ்நாடு மாவட்டத்தைத் தேர்ந்தெடுக்கவும். NilamTech "
              "தமிழ்நாட்டுக்கு மட்டுமே. உங்கள் மாவட்டம் இல்லையென்றால் அருகில் உள்ள மாவட்டத்தைத் தேர்ந்தெடுக்கவும்.",
    },
    "register_village": {
        "en": "Step 2 — village or town is optional. Fill it if you like, or leave it blank.",
        "ta": "படி 2 — கிராமம் அல்லது ஊர் விருப்பம். விரும்பினால் நிரப்பவும், இல்லையென்றால் காலியாக விடவும்.",
    },
    "register_land": {
        "en": "Step 2 — land size:\n"
              "• Enter a number like 2.5.\n"
              "• Choose the unit: acres, cents or hectares.\n"
              "If unsure, give a rough estimate — it does not affect your alerts.",
        "ta": "படி 2 — நில அளவு:\n"
              "• 2.5 போன்ற ஒரு எண்ணை உள்ளிடவும்.\n"
              "• அலகு: ஏக்கர், சென்ட் அல்லது ஹெக்டேர்.\n"
              "தெரியவில்லையென்றால் தோராயமாகக் கொடுங்கள் — இது விழிப்பூட்டல்களைப் பாதிக்காது.",
    },
    "register_soil": {
        "en": "Step 2 — soil type: red, black, alluvial (river), sandy, clay/loam or laterite. "
              "If unsure, choose \"Not sure\". It is used only to rank crop picks.",
        "ta": "படி 2 — மண் வகை: செம்மண், கருமண், வண்டல் (ஆறு), மணல், களிமண்/லோம் அல்லது செங்கல் மண். "
              "தெரியவில்லையென்றால் \"தெரியவில்லை\" தேர்ந்தெடுக்கவும். இது பயிர் பரிந்துரைக்கு மட்டுமே.",
    },
    "register_irrigation": {
        "en": "Step 2 — main water source: canal/river, borewell, open well, tank/pond, rain only, or more "
              "than one source. Pick the main one.",
        "ta": "படி 2 — முக்கிய நீர் ஆதாரம்: கால்வாய்/ஆறு, போர்வெல், திறந்த கிணறு, குளம்/ஊற்று, மழை மட்டும், "
              "அல்லது ஒன்றுக்கு மேற்பட்ட ஆதாரம். முக்கியமானதைத் தேர்ந்தெடுக்கவும்.",
    },
    "register_crops": {
        "en": "Crops you grow or want alerts for is optional. Tick any, or leave all unticked to hear about "
              "every crop we cover.",
        "ta": "நீங்கள் வளர்க்கும் அல்லது விழிப்பூட்டல் வேண்டிய பயிர்கள் விருப்பம். விரும்பியவற்றை டிக் "
              "செய்யவும் அல்லது எதுவும் டிக் செய்யாதீர்கள் — அப்போது எல்லா பயிர்களுக்கும் தகவல் கிடைக்கும்.",
    },
    "register_terms": {
        "en": "Step 3 — tick both boxes:\n"
              "1. You read the terms and understand forecasts are estimates; NilamTech is not liable for losses.\n"
              "2. You agree to receive SMS alerts.\n"
              "Then press Register.",
        "ta": "படி 3 — இரண்டு பெட்டிகளையும் டிக் செய்யவும்:\n"
              "1. விதிமுறைகளைப் படித்தேன்; முன்னறிவிப்புகள் மதிப்பீடுகள் மட்டுமே, இழப்புக்கு NilamTech பொறுப்பல்ல.\n"
              "2. SMS விழிப்பூட்டல் பெற ஒப்புக்கொள்கிறேன்.\n"
              "பிறகு Register அழுத்தவும்.",
    },
    "after_register": {
        "en": "After pressing Register we text a 6-digit code to your number. Enter it on the confirmation page "
              "to confirm your number. Then we text you about once a month after each forecast update, in your "
              "chosen language.",
        "ta": "பதிவு செய்த பிறகு உங்கள் எண்ணுக்கு 6 இலக்கக் குறியீட்டை SMS-ல் அனுப்புவோம். உறுதிப்படுத்தல் "
              "பக்கத்தில் அதை உள்ளிடவும். பிறகு ஒவ்வொரு முன்னறிவிப்பு புதுப்பிப்புக்குப் பிறகும், நீங்கள் "
              "தேர்ந்தெடுத்த மொழியில் மாதத்திற்கு சுமார் ஒருமுறை SMS அனுப்புவோம்.",
    },
    "account_edit": {
        "en": "This assistant cannot look up or change accounts. To update your details, open /account/edit/ "
              "on this website, enter your registered mobile number and confirm the 6-digit code we text you. "
              "If your number is already registered, registering again with the same number and confirming the "
              "code updates your details. You can also contact the NilamTech team with your registered number.",
        "ta": "இந்த உதவியாளரால் கணக்கைப் பார்க்கவோ மாற்றவோ முடியாது. விவரங்களை மாற்ற இந்த இணையதளத்தில் "
              "/account/edit/ பக்கத்தைத் திறந்து, பதிவு செய்த மொபைல் எண்ணை உள்ளிட்டு, அனுப்பப்படும் 6 இலக்கக் "
              "குறியீட்டை உறுதிப்படுத்தவும். ஏற்கனவே பதிவு செய்த எண்ணுடன் மீண்டும் பதிவு செய்து குறியீட்டை "
              "உறுதிப்படுத்தினாலும் விவரங்கள் புதுப்பிக்கப்படும். NilamTech குழுவைத் தொடர்பு கொள்ளவும்.",
    },
    "privacy": {
        "en": "Use the form at /account/ on this website to stop SMS or delete your account and data. "
              "Enter your registered mobile number and tick the confirmation box; we then text a 6-digit code "
              "to that number and you enter it to verify it is yours. Deleting stops SMS at once and erases "
              "the account after 14 days; you can cancel the deletion within 14 days using the recovery link or "
              "the cancel option on that page. Stopping SMS and deleting accounts is done only through that "
              "website form, not by replying to SMS. SMS logs are removed after 50 days (or when the account is "
              "deleted). A deletion record keeps only the date and action.",
        "ta": "SMS நிறுத்த அல்லது கணக்கு மற்றும் தரவை நீக்க, இந்த இணையதளத்தில் /account/ படிவத்தைப் பயன்படுத்தவும். "
              "பதிவு செய்த மொபைல் எண்ணை உள்ளிட்டு உறுதிப்படுத்தல் பெட்டியைத் தேர்ந்தெடுக்கவும்; பிறகு அந்த "
              "எண்ணுக்கு 6 இலக்கக் குறியீட்டை SMS-ல் அனுப்புவோம், அது உங்களுடையதா என உறுதிப்படுத்த அதை உள்ளிடவும். "
              "நீக்கினால் உடனே SMS நிற்கும்; கணக்கு 14 நாட்களுக்குப் பிறகு அழிக்கப்படும். அந்த 14 நாட்களுக்குள் "
              "மீட்பு இணைப்பு அல்லது அந்தப் பக்கத்தில் ரத்து செய்யும் விருப்பத்தைப் பயன்படுத்தி நீக்கத்தை "
              "ரத்து செய்யலாம். SMS நிறுத்துவதும் கணக்கை நீக்குவதும் இந்த இணையதளப் படிவம் வழியாக மட்டுமே "
              "செய்யப்படும்; SMS-க்கு பதிலளிப்பதன் மூலம் அல்ல. SMS பதிவுகள் 50 நாட்களுக்குப் பிறகு "
              "(அல்லது கணக்கு நீக்கப்பட்டதும்) நீக்கப்படும். நீக்கப்பட்டதற்கான பதிவில் தேதியும் செயலும் "
              "மட்டுமே இருக்கும்.",
    },
    "contact": {
        "en": "This website does not list a phone number or email yet. This assistant is automated and cannot "
              "read or change your account. Never share passwords or OTPs.",
        "ta": "இந்த இணையதளத்தில் தொலைபேசி எண் அல்லது மின்னஞ்சல் இன்னும் பட்டியலிடப்படவில்லை. இது தானியங்கி "
              "உதவியாளர்; உங்கள் கணக்கைப் பார்க்கவோ மாற்றவோ முடியாது. கடவுச்சொல் அல்லது OTP பகிர வேண்டாம்.",
    },
    "thanks": {
        "en": "You are welcome. Ask me again any time about registration, SMS alerts or crop picks.",
        "ta": "மகிழ்ச்சி! பதிவு, SMS விழிப்பூட்டல் அல்லது பயிர் பரிந்துரை பற்றி மீண்டும் எப்போது வேண்டுமானாலும் கேளுங்கள்.",
    },
    "how_it_works": {
        "en": "NilamTech fits an ARIMA model to past AgMarknet mandi prices, forecasts the price at harvest, "
              "and keeps crops expected to be at least 5% above their seasonal baseline (same-month prices "
              "over recent years, or the 12-month average when history is short). Each pick also shows an 80% "
              "price range and the statewide arrivals signal. Forecasts are estimates, not guarantees - "
              "weather, pests and policy can change prices.",
        "ta": "NilamTech கடந்த AgMarknet மண்டி விலைகளில் ARIMA மாதிரியைப் பொருத்தி, அறுவடைக் கால விலையை "
              "முன்னறிவிக்கிறது. பருவகால அடிப்படை விலையை விட குறைந்தது 5% அதிக விலை எதிர்பார்க்கும் பயிர்களை "
              "மட்டும் வைக்கிறது; ஒவ்வொரு பரிந்துரையும் 80% விலை வரம்பையும் மாநில வரத்து சமிக்ஞையையும் "
              "காட்டும். இவை மதிப்பீடுகள் மட்டுமே, உத்தரவாதம் அல்ல — வானிலை, பூச்சிகள், கொள்கை மாற்றங்கள் "
              "விலையை மாற்றலாம்.",
    },
    "fallback": {
        "en": "Sorry, I did not understand that. Type \"help\" to see what I can answer, or try \"how to "
              "register\", \"district\", \"soil\" or \"best crops in Salem\".",
        "ta": "மன்னிக்கவும், அது புரியவில்லை. \"help\" என்று டைப் செய்யவும் அல்லது \"எப்படி பதிவு செய்வது\", "
              "\"மாவட்டம்\", \"மண்\" போன்று கேட்கவும்.",
    },
}


def _has(text: str, *words: str) -> bool:
    for w in words:
        if w.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text):
                return True
        elif w in text:
            return True
    return False


def _msg(intent: str, lang: str) -> str:
    return MESSAGES[intent][lang]


def _result(reply: str, intent: str, suggestions=None, links=None, lang: str = "en"):
    if suggestions is None:
        suggestions = TA_SUGGESTIONS if lang == "ta" else DEFAULT_SUGGESTIONS
    items = []
    for suggestion in suggestions:
        items.append(localize.tr(suggestion, lang) if lang == "ta" else suggestion)
    return {"reply": reply, "intent": intent,
            "suggestions": items,
            "links": [{"label": localize.tr(label, lang) if lang == "ta" else label, "url": url}
                      for label, url in (links or [])]}


def welcome(lang: str = "en"):
    return _result(_msg("welcome", lang), "welcome", lang=lang)


def find_district(text: str):
    for pattern, district in _PLACE_PATTERNS:
        if pattern.search(text):
            return district
    return ""


def find_soil(text: str):
    for word, (key, label) in SOIL_WORDS.items():
        if re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text):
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


def _crop_label(crop, lang: str) -> str:
    if lang == "ta":
        return getattr(crop, "display_name_ta", "") or crop.display_name
    return crop.display_name


def _picks_answer(text: str, lang: str = "en"):
    district = find_district(text)
    soil, soil_label = find_soil(text)
    run = ForecastRun.objects.first()
    if not run:
        reply = ("The first forecast has not been published yet, so I cannot list crop picks. Please check "
                 "back after the next monthly forecast run." if lang == "en" else
                 "முதல் முன்னறிவிப்பு இன்னும் வெளியாகவில்லை. அடுத்த மாத புதுப்பிப்புக்குப் பிறகு பார்க்கவும்.")
        return _result(reply, "picks_empty", links=[("How it works", "/how-it-works/")], lang=lang)
    picks, area = picks_for(run, district, soil, limit=3)
    where = area or STATE_LABEL
    lines = []
    if lang == "ta":
        district_ta = localize.tr(district, lang) if district else ""
        where_ta = localize.tr(where, lang)
        soil_ta = localize.tr(soil_label, lang) if soil_label else ""
        fit_ta = {"best": "சிறந்தது", "suitable": "பொருத்தமானது"}
        if district and area != district:
            lines.append(f"{district_ta} க்கு போதுமான உள்ளூர் தரவு இல்லை; இவை {localize.tr(STATE_LABEL, lang)} பரிந்துரைகள்.")
        else:
            lines.append(f"சமீபத்திய முன்னறிவிப்பு ({run.data_through:%m/%Y}) — {where_ta}"
                         + (f", {soil_ta}" if soil_ta else "") + ":")
        if not picks:
            lines.append("இப்போது 5% எதிர்பார்க்கும் அளவுக்கு எந்தப் பயிரும் இல்லை. வேறு மண் அல்லது அடுத்த "
                         "மாதப் புதுப்பிப்பை முயற்சிக்கவும்.")
            suggestions = TA_SUGGESTIONS
        else:
            for p in picks:
                rec = p["rec"]
                line = (f"- {_crop_label(rec.crop, lang)}: {rec.sow_month:%m/%Y} விதைக்கவும், "
                        f"{rec.harvest_month:%m/%Y} அறுவடை; எதிர்பார்க்கும் விலை ₹{rec.expected_price:,.0f}/"
                        f"குவின்டால் ({rec.gain_pct:+.0f}%)")
                if soil_ta and p["fit"]:
                    line += f" ({soil_ta}: {fit_ta.get(p['fit'], p['fit'])})"
                lines.append(line + ".")
            lines.append("இவை புள்ளிவிவர மதிப்பீடுகள், உத்தரவாதம் அல்ல. உங்கள் உள்ளூர் மண்டி விலையைச் சரிபார்க்கவும்.")
            suggestions = TA_SUGGESTIONS
    else:
        if district and area != district:
            lines.append(f"{district} does not have enough local market history for its own forecast, so these "
                         f"are the {STATE_LABEL} picks.")
        else:
            lines.append(f"Latest forecast (mandi data through {run.data_through:%B %Y}) for {where}"
                         + (f" on {soil_label.lower()}" if soil_label else "") + ":")
        if not picks:
            lines.append(f"No crop currently meets the 5% expected-gain threshold for {where}"
                         + (f" on {soil_label.lower()}" if soil_label else "") + ". Try clearing the soil "
                         "filter or check again after the next monthly update.")
            suggestions = ["Best crops for my district", "How does NilamTech work?", "How do I get SMS alerts?"]
        else:
            for p in picks:
                rec = p["rec"]
                line = (f"- {rec.crop.display_name}: sow {rec.sow_month:%b %Y}, harvest around "
                        f"{rec.harvest_month:%b %Y}; expected Rs {rec.expected_price:,.0f}/quintal, "
                        f"{rec.gain_pct:+.0f}% vs the seasonal baseline")
                if soil_label and p["fit"]:
                    line += f" ({p['fit']} fit for {soil_label.lower()})"
                lines.append(line + ".")
            lines.append("These are statistical estimates, not guarantees. Check your local mandi rate before "
                         "you decide what to plant.")
            suggestions = ["How does NilamTech work?", "How do I get SMS alerts?",
                           "How do I stop SMS or delete my data?"]
    params = {}
    if district:
        params["district"] = district
    if soil:
        params["soil"] = soil
    url = "/?" + urlencode(params) + "#forecasts" if params else "/#forecasts"
    return _result("\n".join(lines), "picks", suggestions=suggestions,
                   links=[("See full picks", url)], lang=lang)


def _crop_answer(crop, crops, lang: str = "en"):
    seasons = list(crop.seasons.all())
    soils = list(crop.soils.all())
    if lang == "ta":
        sowing = ", ".join(f"{localize.tr(s.name, lang)} ({s.label()})" for s in seasons) if seasons else "இன்னும் பதிவு செய்யவில்லை"
        best = [localize.tr(s.get_soil_display(), lang) for s in soils if s.fit == CropSoil.Fit.BEST]
        suitable = [localize.tr(s.get_soil_display(), lang) for s in soils if s.fit == CropSoil.Fit.SUITABLE]
        soil_text = ""
        if best:
            soil_text += "சிறந்த மண்: " + ", ".join(best) + ". "
            if suitable:
                soil_text += "பொருத்தமான மண்: " + ", ".join(suitable) + ". "
        reply = (f"{_crop_label(crop, lang)}: சுமார் {crop.avg_growth_days} நாட்களில் அறுவடை. "
                 f"விதைப்பு காலம்: {sowing}. {soil_text}"
                 "இவை தோராயமான வழிகாட்டிகள், உத்தரவாதம் அல்ல. தற்போதைய விலைப் பரிந்துரைக்கு உங்கள் மாவட்டம், "
                 "மண்ணைச் சொல்லி கேட்கவும்.")
        return _result(reply, "crop", links=[("Crops we cover", "/#crops")], lang=lang)
    sowing = ", ".join(f"{s.name} ({s.label()})" for s in seasons) if seasons else "not recorded yet"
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
                   suggestions=["Best crops for my district"] + [f"Tell me about {n}" for n in others[:2]],
                   lang=lang)


def _covered_crops(crops, lang: str = "en"):
    if not crops:
        reply = ("No crops are listed yet. Crops appear after the first forecast run." if lang == "en" else
                 "இன்னும் பயிர்கள் பட்டியலிடப்படவில்லை. முதல் முன்னறிவிப்புக்குப் பிறகு தோன்றும்.")
        return _result(reply, "crops_empty", links=[("How it works", "/how-it-works/")], lang=lang)
    if lang == "ta":
        names = [_crop_label(c, lang) for c in crops]
        return _result("நாங்கள் கவர் செய்யும் பயிர்கள்: " + ", ".join(names)
                       + ". ஏதேனும் ஒன்றைப் பற்றி கேட்கலாம்.", "crops",
                       links=[("Crops we cover", "/#crops")], lang=lang)
    names = [c.display_name for c in crops]
    return _result("Crops we currently cover: " + ", ".join(names) + ". Ask me about any one of them for its "
                   "growing time, sowing months and soil fit.", "crops",
                   suggestions=[f"Tell me about {names[0]}", "Best crops for my district"] + DEFAULT_SUGGESTIONS[:2],
                   links=[("Crops we cover", "/#crops")], lang=lang)


def _is_tamil_question(text: str, original: str) -> bool:
    if _TAMIL_RE.search(original):
        return True
    return text in ("tamil", "in tamil", "tamil please", "speak tamil", "tamil la", "tamizh",
                    "தமிழ்", "தமிழில்")


def _privacy_request(text: str) -> bool:
    if "opt out" in text or "opt-out" in text or "delete my" in text or "stop sms" in text:
        return True
    priv_words = ("unsubscribe", "stop", "privacy", "delete", "erase", "remove", "நிறுத்த", "நீக்க", "ரத்து")
    priv_targets = ("sms", "alert", "alerts", "message", "messages", "data", "account", "number",
                    "details", "consent", "personal", "privacy", "unsubscribe", "contact", "registered",
                    "விழிப்பூட்டல்", "தரவு", "கணக்கு", "எண்", "தொடர்பு")
    return _has(text, *priv_words) and _has(text, *priv_targets)


def answer(question: str, lang: str = None):
    """Return {reply, intent, suggestions, links} for one plain-text question. Never writes to the database.

    If ``lang`` is passed (e.g. the website is in Tamil), the answer uses that language even when the
    question is typed in English. Otherwise the question's script decides the language.
    """
    original = question or ""
    text = re.sub(r"\s+", " ", original).strip().lower()
    detected = "ta" if _is_tamil_question(text, original) else "en"
    lang = lang if lang in ("en", "ta") else detected
    if not text:
        return welcome(lang)
    if len(text) > MAX_QUESTION:
        return _result(f"Please keep your question under {MAX_QUESTION} characters and try again.",
                       "too_long", lang=lang)

    if len(text) <= 30 and (_has(text, "hi", "hello", "hey", "vanakkam", "namaskar", "namaste",
                                   "வணக்கம்") or text == "good morning"):
        return welcome(lang)
    if _has(text, "thanks", "thank", "bye", "goodbye", "நன்றி"):
        return _result(_msg("thanks", lang), "thanks", lang=lang)

    # Account / privacy requests first so "stop sms" is never confused with "get sms".
    if _privacy_request(text):
        return _result(_msg("privacy", lang), "privacy",
                       suggestions=["How do I get SMS alerts?", "How does NilamTech work?",
                                    "What crops do you cover?"],
                       links=[("Stop SMS or delete your data", "/account/"),
                              ("Edit your details", "/account/edit/"),
                              ("Terms and disclaimers", "/terms/")],
                       lang=lang)

    if _has(text, "contact", "email", "helpline", "support", "தொடர்பு") or "talk to" in text \
            or "speak to" in text or "human" in text or "customer care" in text:
        return _result(_msg("contact", lang), "contact",
                       links=[("Terms and disclaimers", "/terms/")], lang=lang)

    crops = list(Crop.objects.prefetch_related("seasons", "soils").order_by("display_name"))
    crop = find_crop(text, crops)

    wants_covered = _has(text, "cover", "covers", "available", "supported", "list") and "crop" in text
    wants_picks = (
        (_has(text, "best", "which", "what", "recommend", "recommendation", "picks", "pick", "top")
         and _has(text, "crop", "crops", "plant", "sow", "grow", "picks", "pick", "season"))
        or _has(text, "picks", "recommend", "recommendation")
        or "what should i plant" in text or "what should i sow" in text or "what should i grow" in text
        or ("soil" in text and _has(text, "crop", "crops", "grow", "plant", "sow"))
        or _has(text, "பயிர்", "விதை", "அறுவடை")
    ) and not wants_covered and not _has(text, "tick", "registration", "register", "optional")

    if wants_covered:
        return _covered_crops(crops, lang)

    wants_crop_fact = crop is not None and not wants_picks and (
        _has(text, "tell", "about", "when", "sow", "sowing", "harvest", "grow", "growing", "days", "soil", "how")
        or not _has(text, "best", "which", "what", "plant", "picks", "recommend")
    )
    if wants_crop_fact:
        return _crop_answer(crop, crops, lang)

    if wants_picks:
        return _picks_answer(text, lang)

    # ---- registration help (short, field-by-field) ----
    reg_words = ("register", "registration", "sign up", "signup", "sign-up", "enrol", "enroll", "apply",
                 "subscribe", "get sms", "sms alert", "sms alerts", "create account", "new account",
                 "steps", "procedure", "get started", "பதிவு", "பதிவு செய்வது", "விழிப்பூட்டல்")
    register_asked = _has(text, *reg_words) or ("sms" in text and _has(text, "get", "receive", "start", "how",
                                                                     "alert", "alerts"))

    has_step_word = _has(text, "step", "படி")
    if has_step_word and _has(text, "1", "one", "first", "முதல்") or _has(text, "first step", "step 1"):
        return _result(_msg("register_step1", lang), "register_step1",
                       links=[("Open registration", "/register/")], lang=lang)
    if has_step_word and _has(text, "2", "two", "second", "இரண்டு") or _has(text, "second step", "step 2"):
        return _result(_msg("register_step2", lang), "register_step2",
                       links=[("Open registration", "/register/")], lang=lang)
    if has_step_word and _has(text, "3", "three", "third", "மூன்று") or _has(text, "third step", "step 3"):
        return _result(_msg("register_step3", lang), "register_step3",
                       links=[("Open registration", "/register/")], lang=lang)

    account_words = ("change", "edit", "update", "wrong", "already", "existing", "duplicate", "forgot")
    if _has(text, "after register", "after registering", "what happens", "next step", "confirmation",
            "otp", "already registered", "already have", "existing number", "duplicate") \
            or (_has(text, *account_words) and _has(text, "number", "detail", "details", "account",
                                                     "registration")):
        is_edit = _has(text, *account_words)
        return _result(_msg("account_edit" if is_edit else "after_register", lang),
                       "account_edit" if is_edit else "after_register",
                       links=[("Edit your details", "/account/edit/")] if is_edit else
                             [("Open registration", "/register/")], lang=lang)

    if _has(text, "phone", "mobile", "number", "மொபைல்", "கைபேசி", "எண்") and not _has(
            text, "district", "village", "land", "soil", "water", "irrigation", "crop"):
        return _result(_msg("register_phone", lang), "register_phone",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "name", "பெயர்") and not _has(text, "district", "village", "crop", "soil"):
        return _result(_msg("register_name", lang), "register_name",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "language", "மொழி") and not wants_picks:
        return _result(_msg("register_language", lang), "register_language", lang=lang)
    if _has(text, "district", "மாவட்டம்") and not wants_picks:
        return _result(_msg("register_district", lang), "register_district",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "village", "town", "taluk", "கிராமம்", "ஊர்"):
        return _result(_msg("register_village", lang), "register_village",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "land", "acre", "acres", "cent", "cents", "hectare", "area", "நிலம்", "ஏக்கர்", "சென்ட்"):
        return _result(_msg("register_land", lang), "register_land",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "soil", "மண்"):
        return _result(_msg("register_soil", lang), "register_soil",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "irrigation", "water", "borewell", "well", "canal", "rainfed", "நீர்", "பாசனம்"):
        return _result(_msg("register_irrigation", lang), "register_irrigation",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "crops of interest", "crops optional", "பயிர்கள்") \
            or (_has(text, "crop", "crops") and _has(text, "tick", "optional", "select", "choose")):
        return _result(_msg("register_crops", lang), "register_crops",
                       links=[("Open registration", "/register/")], lang=lang)
    if _has(text, "terms", "consent", "checkbox", "agree", "accept", "விதிமுறை", "ஒப்புதல்"):
        return _result(_msg("register_terms", lang), "register_terms",
                       links=[("Terms and disclaimers", "/terms/"), ("Open registration", "/register/")],
                       lang=lang)
    if _has(text, "help", "menu", "options", "what can you do", "topics", "உதவி") and not register_asked:
        return _result(_msg("help", lang), "help",
                       links=[("Register for SMS alerts", "/register/"),
                              ("How it works", "/how-it-works/")], lang=lang)

    if register_asked:
        return _result(_msg("register", lang), "register",
                       suggestions=["Step 1", "Phone number format", "Which district?", "Terms and consent"]
                       if lang == "en" else ["படி 1", "மொபைல் எண்", "மாவட்டம்", "விதிமுறைகள்"],
                       links=[("Register for SMS alerts", "/register/")], lang=lang)

    if _has(text, "how", "arima", "forecast", "forecasts", "predict", "prediction", "model", "accuracy",
            "reliable", "guarantee", "work", "works", "limit", "limits") or "cannot predict" in text \
            or _has(text, "முன்னறிவிப்பு", "எப்படி வேலை"):
        return _result(_msg("how_it_works", lang), "how_it_works",
                       suggestions=["Best crops for my district", "How do I get SMS alerts?",
                                    "What crops do you cover?"],
                       links=[("How it works", "/how-it-works/"), ("What we cannot predict", "/how-it-works/#limits")],
                       lang=lang)

    return _result(_msg("fallback", lang), "fallback", lang=lang)
