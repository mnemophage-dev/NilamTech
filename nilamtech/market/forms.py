import re

from django import forms
from django.utils import timezone

from .districts import TN_DISTRICTS
from .models import TERMS_VERSION, Crop, Farmer

# Forecasts are built from Tamil Nadu mandi data, so registration is limited to Tamil Nadu districts.
# (The list lives in districts.py so the data importer and the website agree on spellings.)

PHONE_PATTERN = r"^\s*(\+?91|0)?[\s-]?[6-9]\d{4}[\s-]?\d{5}\s*$"


class FarmerRegistrationForm(forms.ModelForm):
    """One form, shown to the farmer in three steps (see STEPS)."""

    district = forms.ChoiceField(
        label="District", help_text="We use your district and soil to choose which crops to text you about.",
        choices=[("", "Choose your district")] + [(d, d) for d in TN_DISTRICTS],
    )
    land_area = forms.DecimalField(
        label="Land you farm", min_value=0.01, max_value=100000, decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "any", "inputmode": "decimal", "placeholder": "e.g. 2.5"}),
        error_messages={"required": "Enter how much land you farm.",
                        "min_value": "Land area must be more than zero."},
    )
    land_unit = forms.ChoiceField(label="Unit", choices=Farmer.LandUnit.choices, initial=Farmer.LandUnit.ACRE)
    soil_type = forms.ChoiceField(
        label="Soil type", choices=[("", "Choose soil type")] + list(Farmer.Soil.choices),
        error_messages={"required": "Choose a soil type, or pick \u201cNot sure\u201d."},
    )
    irrigation = forms.ChoiceField(
        label="Main water source", choices=[("", "Choose water source")] + list(Farmer.Irrigation.choices),
        error_messages={"required": "Choose your main water source."},
    )
    crops_of_interest = forms.ModelMultipleChoiceField(
        queryset=Crop.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Crops you grow, or want alerts for",
        help_text="Leave all unticked to hear about every crop we cover.",
    )
    accept_terms = forms.BooleanField(
        required=True,
        label="I have read and understood the terms and disclaimers above, including that NilamTech is not responsible for any loss of income or other loss.",
        error_messages={"required": "Tick this box to confirm you have read the terms and disclaimers."},
    )
    sms_consent = forms.BooleanField(
        required=True, label="I agree to receive crop-planning SMS alerts on this number.",
        error_messages={"required": "Tick this box so we can send you SMS alerts."},
    )

    # field groups for the three steps; the template renders from this
    STEPS = [
        {"key": "farmer", "title": "About you", "fields": ["name", "phone", "language"]},
        {"key": "land", "title": "Your land",
         "fields": ["district", "village", "land_area", "land_unit", "soil_type", "irrigation", "crops_of_interest"]},
        {"key": "terms", "title": "Terms and consent", "fields": ["accept_terms", "sms_consent"]},
    ]

    class Meta:
        model = Farmer
        fields = ["name", "phone", "language", "district", "village", "land_area", "land_unit",
                  "soil_type", "irrigation", "crops_of_interest", "sms_consent"]
        labels = {"name": "Your name", "phone": "Mobile number", "language": "Language for SMS alerts",
                  "village": "Village or town"}
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Full name"}),
            "phone": forms.TextInput(attrs={
                "placeholder": "98765 43210", "inputmode": "tel", "autocomplete": "tel",
                "pattern": PHONE_PATTERN, "title": "A 10-digit Indian mobile number, e.g. 98765 43210"}),
            "village": forms.TextInput(attrs={"placeholder": "Village, town or taluk"}),
        }
        error_messages = {"name": {"required": "Enter your name."},
                          "phone": {"required": "Enter your mobile number."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crops_of_interest"].queryset = Crop.objects.filter(is_forecastable=True)
        self.fields["language"].help_text = "Your alerts will be sent in this language."
        self.fields["phone"].help_text = "We send alerts to this number."
        self.fields["village"].required = False

    def validate_unique(self):
        pass      # never reveal whether a number is registered; the view ignores repeats

    def clean_phone(self):
        raw = re.sub(r"[\s\-()]", "", self.cleaned_data["phone"])
        if re.fullmatch(r"(?:\+?91|0)?([6-9]\d{9})", raw):       # Indian mobile -> E.164
            return "+91" + re.fullmatch(r"(?:\+?91|0)?([6-9]\d{9})", raw).group(1)
        if re.fullmatch(r"\+[1-9]\d{7,14}", raw):
            return raw
        raise forms.ValidationError("Enter a valid mobile number, e.g. 98765 43210")

    def save(self, commit=True):
        farmer = super().save(commit=False)
        farmer.terms_accepted_at = timezone.now()
        farmer.terms_version = TERMS_VERSION
        if commit:
            farmer.save()
            self.save_m2m()
        return farmer

    def step_blocks(self):
        """[(step_dict, [bound fields])] for the template."""
        return [(s, [self[f] for f in s["fields"]]) for s in self.STEPS]

    def first_step_with_errors(self):
        for i, s in enumerate(self.STEPS):
            if any(self.errors.get(f) for f in s["fields"]):
                return i
        return 0
