"""Compose + send SMS via Twilio."""
from django.conf import settings

TA_MONTHS = ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்",
             "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"]


def _month(d, lang):
    return f"{TA_MONTHS[d.month - 1]} {d.year}" if lang == "ta" else d.strftime("%b %Y")


def build_message(farmer, recs, area=""):
    """recs: Recommendation objects (rank order), already filtered for this farmer.
    area: the district the forecasts are for ('' = Tamil Nadu-wide).
    English text avoids the Rs symbol so it stays in cheap GSM-7 encoding (Tamil is UCS-2)."""
    if not recs:
        return None
    lang = farmer.language
    top = recs[0]
    where = area or ("தமிழ்நாடு" if lang == "ta" else "Tamil Nadu")
    if lang == "ta":
        name = top.crop.display_name_ta or top.crop.display_name
        msg = (f"NilamTech ({where}): {_month(top.sow_month, lang)} மாதத்தில் {name} விதைக்கவும்; "
               f"{_month(top.harvest_month, lang)} அறுவடை. எதிர்பார்க்கும் விலை "
               f"₹{top.expected_price:,.0f}/குவிண்டால் (கடந்த 12 மாத சராசரியை விட {top.gain_pct:+.0f}%).")
        more = [f"{(r.crop.display_name_ta or r.crop.display_name)} ({r.gain_pct:+.0f}%)" for r in recs[1:]]
        if more:
            msg += " மேலும்: " + ", ".join(more)
        return msg

    msg = (f"NilamTech ({where}): Plant {top.crop.display_name} in {_month(top.sow_month, lang)}, "
           f"harvest ~{_month(top.harvest_month, lang)}. Expected price Rs {top.expected_price:,.0f}/quintal "
           f"({top.gain_pct:+.0f}% vs last-12-month avg).")
    more = [f"{r.crop.display_name} ({r.gain_pct:+.0f}%)" for r in recs[1:]]
    if more:
        msg += " Also good: " + ", ".join(more) + "."
    return msg


def send_sms(to: str, body: str):
    """Returns (sid, status). Raises on Twilio errors."""
    from twilio.rest import Client  # imported lazily so the site runs without Twilio configured

    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    kwargs = {"to": to, "body": body}
    if settings.TWILIO_MESSAGING_SERVICE_SID:
        kwargs["messaging_service_sid"] = settings.TWILIO_MESSAGING_SERVICE_SID
    else:
        kwargs["from_"] = settings.TWILIO_FROM_NUMBER
    msg = client.messages.create(**kwargs)
    return msg.sid, msg.status
