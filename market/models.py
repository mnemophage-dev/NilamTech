from django.core.validators import RegexValidator
from django.db import models


class Crop(models.Model):
    name = models.CharField(max_length=120, unique=True, help_text="Exact AgMarknet commodity name")
    display_name = models.CharField(max_length=120)
    display_name_ta = models.CharField(max_length=120, blank=True)
    avg_growth_days = models.PositiveSmallIntegerField()
    growth_data_source = models.CharField(max_length=200, blank=True)
    is_forecastable = models.BooleanField(default=False, help_text="Set by run_forecasts")

    class Meta:
        ordering = ["display_name"]

    def __str__(self):
        return self.display_name

    def sowing_summary(self) -> str:
        """e.g. 'Jun-Jul, Sep-Oct, Jan-Feb' (empty if no sowing windows are recorded)."""
        return ", ".join(s.label() for s in self.seasons.all())

    def best_soils(self) -> list[str]:
        return [s.get_soil_display() for s in self.soils.all() if s.fit == CropSoil.Fit.BEST]


class MarketRecord(models.Model):
    """One row per crop, district and month, from AgMarknet (district spellings are normalised by
    market/districts.py). The Tamil Nadu-wide series is not stored: run_forecasts builds it by combining
    the districts (arrivals added up, price averaged weighted by arrivals)."""
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="records")
    district = models.CharField(max_length=60, blank=True, default="", db_index=True)
    month = models.DateField(help_text="First day of the month")
    arrival_qty_mt = models.DecimalField(max_digits=14, decimal_places=2)
    modal_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Rs/quintal")

    class Meta:
        ordering = ["crop", "district", "month"]
        constraints = [models.UniqueConstraint(fields=["crop", "district", "month"], name="uniq_crop_district_month")]

    def __str__(self):
        return f"{self.crop} {self.district or 'Tamil Nadu'} {self.month:%b %Y}"


class ForecastRun(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    data_through = models.DateField()
    horizon_months = models.PositiveSmallIntegerField()
    skipped = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Run {self.pk} ({self.created_at:%Y-%m-%d})"


class Forecast(models.Model):
    class Metric(models.TextChoices):
        PRICE = "modal_price", "Modal price (Rs/quintal)"
        ARRIVALS = "arrival_qty", "Market arrivals (tonnes)"

    run = models.ForeignKey(ForecastRun, on_delete=models.CASCADE, related_name="forecasts")
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="forecasts")
    district = models.CharField(max_length=60, blank=True, default="", help_text='"" = Tamil Nadu-wide')
    metric = models.CharField(max_length=20, choices=Metric.choices)
    target_month = models.DateField()
    value = models.FloatField()
    lower = models.FloatField()
    upper = models.FloatField()
    arima_order = models.CharField(max_length=20)
    aic = models.FloatField()
    backtest_mape = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["run", "crop", "district", "metric", "target_month"]
        indexes = [models.Index(fields=["crop", "metric", "target_month"])]
        constraints = [models.UniqueConstraint(fields=["run", "crop", "district", "metric", "target_month"],
                                               name="uniq_forecast_point_district")]


class Recommendation(models.Model):
    run = models.ForeignKey(ForecastRun, on_delete=models.CASCADE, related_name="recommendations")
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE)
    district = models.CharField(max_length=60, blank=True, default="", db_index=True,
                                help_text='"" = Tamil Nadu-wide; rank is within this area')
    rank = models.PositiveSmallIntegerField()
    season = models.CharField(max_length=40, blank=True, help_text="Sowing season the sow month falls in")
    sow_month = models.DateField()
    harvest_month = models.DateField()
    expected_price = models.FloatField()
    baseline_price = models.FloatField()
    gain_pct = models.FloatField()
    # 80% forecast interval at harvest and the statewide arrivals signal (nullable: older rows lack them)
    price_low = models.FloatField(null=True, blank=True)
    price_high = models.FloatField(null=True, blank=True)
    arrivals_change_pct = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["run", "district", "rank"]


class CropSeason(models.Model):
    """A window of months in which a crop is normally sown (a crop can have several)."""
    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="seasons")
    name = models.CharField(max_length=60, help_text="e.g. Kuruvai, Samba, Rabi, Summer")
    sow_start_month = models.PositiveSmallIntegerField(help_text="1 = January ... 12 = December")
    sow_end_month = models.PositiveSmallIntegerField(help_text="May be earlier than the start: the window wraps the year end")

    class Meta:
        ordering = ["crop", "sow_start_month"]

    def label(self) -> str:
        names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        a, b = names[self.sow_start_month - 1], names[self.sow_end_month - 1]
        return a if a == b else f"{a}-{b}"

    def __str__(self):
        return f"{self.crop}: {self.name} ({self.label()})"


class CropSoil(models.Model):
    """How well a crop grows on a soil type. A soil with no row is treated as poorly suited."""
    class Fit(models.TextChoices):
        BEST = "best", "Best"
        SUITABLE = "suitable", "Suitable"

    SOIL_CHOICES = [("red", "Red soil"), ("black", "Black soil"), ("alluvial", "Alluvial (river) soil"),
                    ("sandy", "Sandy soil"), ("clay", "Clay or loam"), ("laterite", "Laterite soil")]

    crop = models.ForeignKey(Crop, on_delete=models.CASCADE, related_name="soils")
    soil = models.CharField(max_length=10, choices=SOIL_CHOICES)
    fit = models.CharField(max_length=10, choices=Fit.choices)

    class Meta:
        ordering = ["crop", "fit", "soil"]
        constraints = [models.UniqueConstraint(fields=["crop", "soil"], name="uniq_crop_soil")]

    def __str__(self):
        return f"{self.crop} on {self.get_soil_display()}: {self.get_fit_display()}"


phone_validator = RegexValidator(r"^\+[1-9]\d{7,14}$", "Enter a valid phone number, e.g. +919876543210")


# Bump this whenever market/templates/market/_terms_body.html changes in a way farmers must re-accept.
TERMS_VERSION = "2027-01-v1"


class Farmer(models.Model):
    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        TAMIL = "ta", "தமிழ் (Tamil)"

    class LandUnit(models.TextChoices):
        ACRE = "acre", "Acres"
        CENT = "cent", "Cents"
        HECTARE = "hectare", "Hectares"

    class Soil(models.TextChoices):
        RED = "red", "Red soil"
        BLACK = "black", "Black soil"
        ALLUVIAL = "alluvial", "Alluvial (river) soil"
        SANDY = "sandy", "Sandy soil"
        CLAY = "clay", "Clay or loam"
        LATERITE = "laterite", "Laterite soil"
        UNSURE = "unsure", "Not sure"

    class Irrigation(models.TextChoices):
        CANAL = "canal", "Canal or river"
        BOREWELL = "borewell", "Borewell or tube well"
        OPEN_WELL = "open_well", "Open well"
        TANK = "tank", "Tank or pond"
        RAINFED = "rainfed", "Rain only"
        MIXED = "mixed", "More than one source"

    # step 1 - the farmer
    name = models.CharField(max_length=120)
    phone = models.CharField(
        max_length=16, unique=True, validators=[phone_validator],
        error_messages={"unique": "This number is already registered."},
    )
    language = models.CharField(max_length=2, choices=Language.choices, default=Language.ENGLISH)

    # step 2 - the land
    district = models.CharField(max_length=80, blank=True)
    village = models.CharField(max_length=100, blank=True)
    land_area = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    land_unit = models.CharField(max_length=8, choices=LandUnit.choices, default=LandUnit.ACRE)
    soil_type = models.CharField(max_length=10, choices=Soil.choices, blank=True)
    irrigation = models.CharField(max_length=10, choices=Irrigation.choices, blank=True)
    crops_of_interest = models.ManyToManyField(Crop, blank=True, help_text="Empty = all crops")

    # step 3 - terms and consent
    sms_consent = models.BooleanField(default=False)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_version = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)
    registered_at = models.DateTimeField(auto_now_add=True)

    # self-service deletion request (erased after the grace period unless recovered)
    deletion_requested_at = models.DateTimeField(null=True, blank=True)
    deletion_scheduled_for = models.DateTimeField(null=True, blank=True, db_index=True)
    deletion_token = models.CharField(max_length=64, blank=True, default="")
    sms_consent_before_deletion = models.BooleanField(null=True, blank=True)

    def __str__(self):
        return f"Farmer #{self.pk}"

    @property
    def masked_phone(self) -> str:
        """Display form for dashboards: keep country code and last 4 digits only."""
        digits = "".join(c for c in self.phone if c.isdigit())
        if len(digits) < 6:
            return "\u2022\u2022\u2022\u2022\u2022"
        return f"+{digits[:2]} \u2022\u2022\u2022\u2022\u2022 {digits[-4:]}"


class SMSLog(models.Model):
    farmer = models.ForeignKey(Farmer, on_delete=models.CASCADE, related_name="sms_logs")
    run = models.ForeignKey(ForecastRun, on_delete=models.CASCADE, related_name="sms_logs")
    body = models.TextField()
    twilio_sid = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=20, default="pending")
    error = models.TextField(blank=True)
    sent_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farmer", "run"], name="one_sms_per_farmer_per_run")]


class StaffProfile(models.Model):
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="staff")
    role = models.CharField(max_length=5, choices=[("owner", "Owner"), ("data", "Data admin")])
    totp_secret = models.CharField(max_length=32)
    last_step = models.BigIntegerField(default=0)
    failures = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)


class AdminInvite(models.Model):
    code_hash = models.CharField(max_length=64, unique=True)
    email = models.EmailField(blank=True)
    role = models.CharField(max_length=5)
    created_by = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class DeletionRecord(models.Model):
    """Proof that a deletion happened. Never holds personal details."""
    kind = models.CharField(max_length=10)
    reason = models.CharField(max_length=30)
    by = models.ForeignKey("auth.User", on_delete=models.PROTECT, null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True)


class PhoneVerification(models.Model):
    """One phone-ownership check: a 6-digit code sent by SMS for a specific purpose.

    Codes are stored only as an HMAC hash; the plain code never touches the database.
    """
    PURPOSE_REGISTER = "register"
    PURPOSE_ACCOUNT = "account"
    PURPOSE_EDIT = "edit"
    PURPOSE_CHOICES = [
        (PURPOSE_REGISTER, "Registration"),
        (PURPOSE_ACCOUNT, "Stop/delete request"),
        (PURPOSE_EDIT, "Profile edit"),
    ]

    phone = models.CharField(max_length=16, db_index=True)
    purpose = models.CharField(max_length=12, choices=PURPOSE_CHOICES)
    action = models.CharField(max_length=12, blank=True)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.purpose} verification #{self.pk}"


class RateLimitBucket(models.Model):
    """Fixed-window request counter shared across processes (e.g. public forms and sign-in)."""
    key = models.CharField(max_length=255, unique=True)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.key}: {self.count}"


class PendingBatch(models.Model):
    """Cleaned crop-data rows waiting for (or already given) an admin decision.

    Rows hold crop, district, month, arrivals and price only - never personal data.
    """
    source = models.CharField(max_length=200)
    rows = models.JSONField()
    dropped = models.JSONField(default=dict)
    status = models.CharField(max_length=8, default="pending")
    created_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
