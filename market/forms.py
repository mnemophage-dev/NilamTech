import re

from django import forms
from django.utils import timezone

from .districts import TN_DISTRICTS
from .models import TERMS_VERSION, Crop, Farmer

# Forecasts are built from Tamil Nadu mandi data, so registration is limited to Tamil Nadu districts.
# (The list lives in districts.py so the data importer and the website agree on spellings.)

PHONE_PATTERN = r"^\s*(\+?91|0)?[\s-]?[6-9]\d{4}[\s-]?\d{5}\s*$"


def normalise_phone(raw):
    """Return an Indian mobile number as +91XXXXXXXXXX, or None if it does not look valid."""
    raw = re.sub(r"[\s\-()]", "", raw or "")
    match = re.fullmatch(r"(?:\+?91|0)?([6-9]\d{9})", raw)
    if match:
        return "+91" + match.group(1)
    if re.fullmatch(r"\+[1-9]\d{7,14}", raw):
        return raw
    return None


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
        phone = normalise_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError("Enter a valid mobile number, e.g. 98765 43210")
        return phone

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


class DataRequestForm(forms.Form):
    """Public self-service form to stop SMS alerts or delete a farmer account."""

    ACTION_CHOICES = [
        ("stop", "Stop SMS alerts (keep my account and land details)"),
        ("delete", "Delete my account and all data (stops SMS now; erased after 14 days)"),
        ("recover", "Cancel a pending deletion and keep my account"),
    ]

    phone = forms.CharField(
        label="Registered mobile number",
        help_text="We text a 6-digit code to this number to confirm it is yours.",
        widget=forms.TextInput(attrs={
            "placeholder": "98765 43210", "inputmode": "tel", "autocomplete": "tel",
            "pattern": PHONE_PATTERN, "title": "A 10-digit Indian mobile number, e.g. 98765 43210"}),
        error_messages={"required": "Enter your registered mobile number."},
    )
    action = forms.ChoiceField(
        label="What would you like to do?",
        choices=ACTION_CHOICES,
        initial="stop",
        widget=forms.RadioSelect,
        error_messages={"required": "Choose Stop SMS or Delete all data."},
    )
    confirm = forms.BooleanField(
        required=True,
        label="I am the owner of this mobile number and I understand this request is handled as described on this page.",
        error_messages={"required": "Tick the confirmation box to continue."},
    )

    def clean_phone(self):
        phone = normalise_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError("Enter a valid mobile number, e.g. 98765 43210")
        return phone


class OTPForm(forms.Form):
    code = forms.CharField(
        label="6-digit code",
        max_length=6,
        widget=forms.TextInput(attrs={
            "placeholder": "123456", "inputmode": "numeric", "autocomplete": "one-time-code",
            "pattern": r"\d{6}", "maxlength": "6"}),
        error_messages={"required": "Enter the 6-digit code we sent you."},
    )

    def clean_code(self):
        code = "".join(c for c in self.cleaned_data["code"] if c.isdigit())
        if len(code) != 6:
            raise forms.ValidationError("Enter the 6-digit code we sent you.")
        return code


class PhoneStartForm(forms.Form):
    """Ask for a registered mobile number before sending an edit OTP."""
    phone = forms.CharField(
        label="Registered mobile number",
        help_text="We text a 6-digit code to this number to confirm it is yours.",
        widget=forms.TextInput(attrs={
            "placeholder": "98765 43210", "inputmode": "tel", "autocomplete": "tel",
            "pattern": PHONE_PATTERN, "title": "A 10-digit Indian mobile number, e.g. 98765 43210"}),
        error_messages={"required": "Enter your registered mobile number."},
    )

    def clean_phone(self):
        phone = normalise_phone(self.cleaned_data["phone"])
        if not phone:
            raise forms.ValidationError("Enter a valid mobile number, e.g. 98765 43210")
        return phone


class FarmerEditForm(forms.ModelForm):
    """Self-service update of a farmer's details after phone verification."""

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
    land_unit = forms.ChoiceField(label="Unit", choices=Farmer.LandUnit.choices)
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

    class Meta:
        model = Farmer
        fields = ["name", "language", "district", "village", "land_area", "land_unit",
                  "soil_type", "irrigation", "crops_of_interest", "sms_consent"]
        labels = {"name": "Your name", "language": "Language for SMS alerts",
                  "village": "Village or town", "sms_consent": "I agree to receive crop-planning SMS alerts."}
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name"}),
            "village": forms.TextInput(attrs={"placeholder": "Village, town or taluk"}),
        }
        error_messages = {"name": {"required": "Enter your name."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["crops_of_interest"].queryset = Crop.objects.filter(is_forecastable=True)
        self.fields["village"].required = False
        self.fields["sms_consent"].required = False
        if self.instance.pk:
            self.fields["sms_consent"].initial = self.instance.sms_consent
