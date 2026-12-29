from django.contrib import admin

from . import models

admin.site.register(models.ForecastRun)
admin.site.register(models.SMSLog)


class CropSeasonInline(admin.TabularInline):
    model = models.CropSeason
    extra = 1


class CropSoilInline(admin.TabularInline):
    model = models.CropSoil
    extra = 1


@admin.register(models.Crop)
class CropAdmin(admin.ModelAdmin):
    """Edit a crop's sowing windows and soil suitability right here."""
    list_display = ("display_name", "name", "avg_growth_days", "is_forecastable")
    inlines = [CropSeasonInline, CropSoilInline]


@admin.register(models.MarketRecord)
class MarketRecordAdmin(admin.ModelAdmin):
    list_display = ("crop", "district", "month", "arrival_qty_mt", "modal_price")
    list_filter = ("crop", "district")


@admin.register(models.Forecast)
class ForecastAdmin(admin.ModelAdmin):
    list_display = ("run", "crop", "district", "metric", "target_month", "value", "backtest_mape")
    list_filter = ("run", "crop", "district", "metric")


@admin.register(models.Recommendation)
class RecommendationAdmin(admin.ModelAdmin):
    list_display = ("run", "district", "rank", "crop", "season", "sow_month", "harvest_month", "gain_pct")
    list_filter = ("run", "district", "crop")


@admin.register(models.Farmer)
class FarmerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "district", "land_area", "land_unit", "language", "sms_consent", "is_active", "registered_at")
    list_filter = ("language", "is_active", "district", "soil_type", "irrigation")
    search_fields = ("name", "phone", "village")
    readonly_fields = ("terms_accepted_at", "terms_version")

    def has_delete_permission(self, request, obj=None):
        return False          # delete through /staff/farmers/ so it is recorded


class ReadOnlyAdmin(admin.ModelAdmin):
    """Audit records are shown for inspection only, never edited or deleted here."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(models.PendingBatch)
class PendingBatchAdmin(ReadOnlyAdmin):
    list_display = ("pk", "source", "status", "created_by", "created_at", "reviewed_by", "reviewed_at")
    list_filter = ("status",)


@admin.register(models.DeletionRecord)
class DeletionRecordAdmin(ReadOnlyAdmin):
    list_display = ("kind", "reason", "by", "at")
    list_filter = ("kind",)


@admin.register(models.AdminInvite)
class AdminInviteAdmin(ReadOnlyAdmin):
    list_display = ("role", "email", "created_by", "expires_at", "used_at")
    list_filter = ("role",)
    exclude = ("code_hash",)     # never show the invite hash in the UI
