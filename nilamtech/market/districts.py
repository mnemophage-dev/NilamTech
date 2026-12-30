"""Tamil Nadu districts: the canonical list used by the registration form, plus the different
spellings AgMarknet uses, so a farmer's district always finds its forecast."""
import re

# Canonical names (what farmers pick on the registration form and what is stored everywhere).
TN_DISTRICTS = [
    "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore", "Dharmapuri", "Dindigul",
    "Erode", "Kallakurichi", "Kanchipuram", "Kanyakumari", "Karur", "Krishnagiri", "Madurai",
    "Mayiladuthurai", "Nagapattinam", "Namakkal", "Nilgiris", "Perambalur", "Pudukkottai",
    "Ramanathapuram", "Ranipet", "Salem", "Sivaganga", "Tenkasi", "Thanjavur", "Theni",
    "Thoothukudi", "Tiruchirappalli", "Tirunelveli", "Tirupathur", "Tiruppur", "Tiruvallur",
    "Tiruvannamalai", "Tiruvarur", "Vellore", "Viluppuram", "Virudhunagar",
]

# AgMarknet spelling -> canonical spelling (only the ones that differ). Add new variants here.
ALIASES = {
    "Chengalpet": "Chengalpattu",
    "Kancheepuram": "Kanchipuram",
    "Kannyiakumari": "Kanyakumari",
    "Sivagangai": "Sivaganga",
    "The Nilgiris": "Nilgiris",
    "Thenkasi": "Tenkasi",
    "Thiruchirappalli": "Tiruchirappalli",
    "Thirupathur": "Tirupathur",
    "Thiruppur": "Tiruppur",
    "Thiruvallur": "Tiruvallur",
    "Thiruvannamalai": "Tiruvannamalai",
    "Villupuram": "Viluppuram",
}

_LOOKUP = {re.sub(r"\W+", "", d).lower(): d for d in TN_DISTRICTS}
_LOOKUP.update({re.sub(r"\W+", "", a).lower(): c for a, c in ALIASES.items()})


def canonical(name: str) -> str:
    """Return the canonical district name for any known spelling, or '' if it is not recognised."""
    return _LOOKUP.get(re.sub(r"\W+", "", name or "").lower(), "")
