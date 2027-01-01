import hmac
import json
import secrets
import urllib.request
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.views.generic import FormView, TemplateView

from . import chatbot, localize, otp, ratelimit, sms
from .districts import TN_DISTRICTS
from .forms import (DataRequestForm, FarmerEditForm, FarmerRegistrationForm, OTPForm, PhoneStartForm,
                    normalise_phone)
from .models import (TERMS_VERSION, Crop, CropSoil, Farmer, ForecastRun, PhoneVerification, SMSLog)
from .picks import STATE_LABEL, districts_with_forecasts, picks_for


def _too_many(request, template, context=None, status=429):
    return render(request, template, {**(context or {}), "rate_limited": True}, status=status)


class HomeView(TemplateView):
    template_name = "market/home.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        run = ForecastRun.objects.first()      # newest (Meta.ordering = -created_at)

        district = self.request.GET.get("district", "")
        district = district if district in TN_DISTRICTS else ""
        soil = self.request.GET.get("soil", "")
        soil = soil if soil in dict(CropSoil.SOIL_CHOICES) else ""

        picks, area = picks_for(run, district, soil)
        own = districts_with_forecasts(run) if run else set()
        ctx.update(
            run=run, picks=picks, soil=soil, district=district,
            area=area, area_label=area or STATE_LABEL,
            fallback=bool(district and not area),          # asked for a district that has no forecast of its own
            soil_label=dict(CropSoil.SOIL_CHOICES).get(soil, ""),
            districts_own=[d for d in TN_DISTRICTS if d in own],
            districts_other=[d for d in TN_DISTRICTS if d not in own],
            own_count=len(own), district_total=len(TN_DISTRICTS),
            soils=CropSoil.SOIL_CHOICES,
            crops=Crop.objects.filter(is_forecastable=True).prefetch_related("seasons", "soils"),
        )
        return ctx


class RegisterView(FormView):
    template_name = "market/register.html"
    form_class = FarmerRegistrationForm
    success_url = reverse_lazy("market:registered")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = ctx["form"]
        ctx["start_step"] = form.first_step_with_errors() if form.is_bound else 0
        return ctx

    def post(self, request, *args, **kwargs):
        if not ratelimit.allow(request, "register"):
            return _too_many(request, self.template_name, {"form": self.get_form(), "start_step": 0})
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        data = dict(form.cleaned_data)
        data["crops_of_interest"] = [c.pk for c in data.get("crops_of_interest", [])]
        data["land_area"] = str(data["land_area"])      # session JSON cannot hold Decimal
        request = self.request
        request.session["pending_registration"] = data
        verification, _ = otp.issue(data["phone"], PhoneVerification.PURPOSE_REGISTER,
                                    action="update" if Farmer.objects.filter(phone=data["phone"]).exists() else "create")
        return redirect(reverse("market:verify_register_otp", args=[verification.pk]))


class RegisteredView(TemplateView):
    template_name = "market/registered.html"


def _save_registration(phone, data):
    """Create or update a Farmer from validated registration data (after OTP verification)."""
    crops = Crop.objects.filter(pk__in=data.get("crops_of_interest", []))
    farmer = Farmer.objects.filter(phone=phone).first() or Farmer(phone=phone)
    farmer.name = data["name"]
    farmer.language = data["language"]
    farmer.district = data["district"]
    farmer.village = data.get("village", "")
    farmer.land_area = data["land_area"]
    farmer.land_unit = data["land_unit"]
    farmer.soil_type = data["soil_type"]
    farmer.irrigation = data["irrigation"]
    farmer.sms_consent = bool(data.get("sms_consent"))
    farmer.is_active = True
    farmer.terms_accepted_at = timezone.now()
    farmer.terms_version = TERMS_VERSION
    farmer.save()
    farmer.crops_of_interest.set(crops)
    return farmer


def verify_register_otp(request, pk):
    """Confirm the 6-digit code before creating or updating the farmer account."""
    verification = get_object_or_404(PhoneVerification, pk=pk, purpose=PhoneVerification.PURPOSE_REGISTER)
    data = request.session.get("pending_registration")
    if not data or data.get("phone") != verification.phone:
        return redirect("market:register")
    if verification.consumed_at:
        return redirect("market:registered")
    form = OTPForm(request.POST or None)
    if request.method == "POST":
        if not ratelimit.allow(request, "register"):
            return _too_many(request, "market/otp_verify.html", {"form": form, "verification": verification})
        if form.is_valid() and otp.check(verification, form.cleaned_data["code"]):
            data["land_area"] = Decimal(data["land_area"])
            _save_registration(verification.phone, data)
            request.session.pop("pending_registration", None)
            return redirect("market:registered")
        form.add_error("code", "That code is wrong or has expired. Check the message and try again.")
    return render(request, "market/otp_verify.html", {
        "form": form, "verification": verification, "back_url": reverse("market:register"),
        "resend_url": reverse("market:resend_otp", args=[verification.pk]),
    })


@require_POST
def resend_otp(request, pk):
    verification = get_object_or_404(PhoneVerification, pk=pk)
    purpose = verification.purpose
    scope = {PhoneVerification.PURPOSE_REGISTER: "register",
             PhoneVerification.PURPOSE_ACCOUNT: "account",
             PhoneVerification.PURPOSE_EDIT: "edit"}.get(purpose, "register")
    if not ratelimit.allow(request, scope):
        return HttpResponse(localize.tr("Too many requests. Please wait and try again.",
                                        getattr(request, "nt_lang", "en")), status=429)
    farmer = Farmer.objects.filter(phone=verification.phone).first()
    new_verification, _ = otp.issue(
        verification.phone, purpose, action=verification.action,
        deliver_sms=bool(farmer) if purpose != PhoneVerification.PURPOSE_REGISTER else True)
    if purpose == PhoneVerification.PURPOSE_REGISTER:
        return redirect(reverse("market:verify_register_otp", args=[new_verification.pk]))
    if purpose == PhoneVerification.PURPOSE_ACCOUNT:
        return redirect(reverse("market:verify_account_otp", args=[new_verification.pk]))
    return redirect(reverse("market:verify_edit_otp", args=[new_verification.pk]))


def _cancel_deletion(farmer):
    """Recover a pending self-service deletion and restore the previous SMS consent."""
    restored_consent = bool(farmer.sms_consent_before_deletion)
    farmer.deletion_requested_at = None
    farmer.deletion_scheduled_for = None
    farmer.deletion_token = ""
    farmer.sms_consent_before_deletion = None
    farmer.sms_consent = restored_consent
    farmer.save(update_fields=[
        "deletion_requested_at", "deletion_scheduled_for", "deletion_token",
        "sms_consent_before_deletion", "sms_consent",
    ])


def _perform_account_action(farmer, action, now=None):
    """Apply stop/delete/recover to a farmer. Returns a recovery token for delete."""
    now = now or timezone.now()
    if action == "stop":
        if farmer:
            farmer.sms_consent = False
            farmer.save(update_fields=["sms_consent"])
        return ""
    if action == "recover":
        if farmer and farmer.deletion_scheduled_for and farmer.deletion_scheduled_for > now:
            _cancel_deletion(farmer)
        return ""
    token = secrets.token_urlsafe(32)
    if farmer:
        pending = (farmer.deletion_scheduled_for is not None
                   and farmer.deletion_scheduled_for > now
                   and farmer.deletion_token)
        if pending:
            token = farmer.deletion_token
        else:
            farmer.deletion_requested_at = now
            farmer.deletion_scheduled_for = now + timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS)
            farmer.deletion_token = token
            farmer.sms_consent_before_deletion = farmer.sms_consent
        farmer.sms_consent = False        # no messages while deletion is pending
        farmer.save(update_fields=[
            "deletion_requested_at", "deletion_scheduled_for", "deletion_token",
            "sms_consent_before_deletion", "sms_consent",
        ])
    return token


class DataRequestView(FormView):
    """Public self-service: stop SMS, request deletion (after a 14-day recovery window) or recover.

    The form only verifies the phone by SMS OTP before acting. The response never says whether a
    number is registered: unknown numbers get the same verification page and confirmation.
    """
    template_name = "market/data_request.html"
    form_class = DataRequestForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["done"] = self.request.GET.get("done", "")
        ctx["recover_token"] = self.request.GET.get("recover", "")
        ctx["recovered"] = self.request.GET.get("recovered", "")
        ctx["grace_days"] = settings.ACCOUNT_DELETION_GRACE_DAYS
        return ctx

    def post(self, request, *args, **kwargs):
        if not ratelimit.allow(request, "account"):
            return _too_many(request, self.template_name,
                             {"form": self.get_form(), "grace_days": settings.ACCOUNT_DELETION_GRACE_DAYS})
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        phone = form.cleaned_data["phone"]
        action = form.cleaned_data["action"]
        farmer = Farmer.objects.filter(phone=phone).first()
        verification, _ = otp.issue(phone, PhoneVerification.PURPOSE_ACCOUNT, action=action,
                                    deliver_sms=bool(farmer))
        return redirect(reverse("market:verify_account_otp", args=[verification.pk]))


def verify_account_otp(request, pk):
    """Check the SMS code, then perform the stop/delete/recover action."""
    verification = get_object_or_404(PhoneVerification, pk=pk, purpose=PhoneVerification.PURPOSE_ACCOUNT)
    if verification.consumed_at:
        return redirect("market:data_request")
    form = OTPForm(request.POST or None)
    if request.method == "POST":
        if not ratelimit.allow(request, "account"):
            return _too_many(request, "market/otp_verify.html", {"form": form, "verification": verification})
        if form.is_valid() and otp.check(verification, form.cleaned_data["code"]):
            farmer = Farmer.objects.filter(phone=verification.phone).first()
            token = _perform_account_action(farmer, verification.action)
            url = reverse("market:data_request") + "?done=" + verification.action
            if token:
                url += "&recover=" + token
            return redirect(url)
        form.add_error("code", "That code is wrong or has expired. Check the message and try again.")
    return render(request, "market/otp_verify.html", {
        "form": form, "verification": verification, "back_url": reverse("market:data_request"),
        "resend_url": reverse("market:resend_otp", args=[verification.pk]),
    })


class EditStartView(FormView):
    """Start self-service profile editing by verifying the registered phone."""
    template_name = "market/edit_start.html"
    form_class = PhoneStartForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["done"] = self.request.GET.get("done", "")
        return ctx

    def post(self, request, *args, **kwargs):
        if not ratelimit.allow(request, "edit"):
            return _too_many(request, self.template_name, {"form": self.get_form()})
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        phone = form.cleaned_data["phone"]
        verification, _ = otp.issue(phone, PhoneVerification.PURPOSE_EDIT, action="edit",
                                    deliver_sms=Farmer.objects.filter(phone=phone).exists())
        return redirect(reverse("market:verify_edit_otp", args=[verification.pk]))


def verify_edit_otp(request, pk):
    verification = get_object_or_404(PhoneVerification, pk=pk, purpose=PhoneVerification.PURPOSE_EDIT)
    form = OTPForm(request.POST or None)
    if request.method == "POST":
        if not ratelimit.allow(request, "edit"):
            return _too_many(request, "market/otp_verify.html", {"form": form, "verification": verification})
        if form.is_valid() and otp.check(verification, form.cleaned_data["code"]):
            if not Farmer.objects.filter(phone=verification.phone).exists():
                return render(request, "market/edit_profile.html", {
                    "missing": True, "grace_days": settings.ACCOUNT_DELETION_GRACE_DAYS})
            request.session["edit_phone"] = verification.phone
            request.session["edit_verified_at"] = timezone.now().timestamp()
            return redirect("market:edit_profile")
        form.add_error("code", "That code is wrong or has expired. Check the message and try again.")
    return render(request, "market/otp_verify.html", {
        "form": form, "verification": verification, "back_url": reverse("market:edit_start"),
        "resend_url": reverse("market:resend_otp", args=[verification.pk]),
    })


class EditProfileView(FormView):
    template_name = "market/edit_profile.html"
    form_class = FarmerEditForm

    def _farmer(self):
        phone = self.request.session.get("edit_phone")
        verified_at = float(self.request.session.get("edit_verified_at") or 0)
        if not phone or timezone.now().timestamp() - verified_at > 15 * 60:
            return None
        return Farmer.objects.filter(phone=phone).first()

    def dispatch(self, request, *args, **kwargs):
        self.farmer = self._farmer()
        if not self.farmer:
            return redirect("market:edit_start")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.farmer
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["done"] = self.request.GET.get("done", "")
        ctx["farmer"] = self.farmer
        return ctx

    def post(self, request, *args, **kwargs):
        if not ratelimit.allow(request, "edit"):
            return _too_many(request, self.template_name, {"form": self.get_form(), "farmer": self.farmer})
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        farmer = form.save()
        self.request.session.pop("edit_phone", None)
        self.request.session.pop("edit_verified_at", None)
        return redirect(reverse("market:edit_start") + "?done=1")


def recover_account(request, token):
    """One-click recovery link shown after a self-service deletion request."""
    now = timezone.now()
    farmer = (Farmer.objects.filter(deletion_token=token, deletion_scheduled_for__gt=now).first()
              if token else None)
    if request.method == "POST" and farmer:
        _cancel_deletion(farmer)
        return redirect(reverse("market:data_request") + "?recovered=1")
    return render(request, "market/recover_account.html", {
        "valid_link": bool(farmer),
        "grace_days": settings.ACCOUNT_DELETION_GRACE_DAYS,
    })


class HowItWorksView(TemplateView):
    template_name = "market/how_it_works.html"


class TermsView(TemplateView):
    template_name = "market/terms.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["terms_version"] = TERMS_VERSION
        return ctx


class CreditsView(TemplateView):
    template_name = "market/credits.html"


class AssistantView(TemplateView):
    """Rule-based assistant page (works without JS) plus the JSON endpoint for the chat widget.

    Questions are answered on the fly and never stored. The JSON response is only returned to the widget's
    AJAX request; a plain form post renders the assistant page with the question and answer.
    """
    template_name = "market/assistant.html"

    def _lang(self):
        return getattr(self.request, "nt_lang", "en")

    def get(self, request, *args, **kwargs):
        question = request.GET.get("q", "").strip()
        return self._page(question)

    def post(self, request, *args, **kwargs):
        lang = self._lang()
        if not ratelimit.allow(request, "assistant"):
            message = localize.tr("Too many questions right now. Please wait a minute and try again.", lang)
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({"reply": message, "intent": "rate_limited",
                                     "suggestions": [], "links": []}, status=429)
            return HttpResponse(message, status=429)
        question = request.POST.get("message", "").strip()
        result = chatbot.answer(question, lang)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse(result)
        return self._page(question, result)

    def _page(self, question, result=None):
        lang = self._lang()
        context = {
            "welcome": chatbot.welcome(lang),
            "question": question,
            "result": result or (chatbot.answer(question, lang) if question else chatbot.welcome(lang)),
        }
        return render(self.request, self.template_name, context)


def _post_alert(task, detail):
    """Best-effort failure notification to ALERT_WEBHOOK_URL (Slack/Discord/your own endpoint)."""
    url = settings.ALERT_WEBHOOK_URL
    if not url:
        return
    body = json.dumps({"task": task, "error": detail[:2000]}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:  # noqa: BLE001 - alerting must never break the task response
        pass


def _task_guard(request):
    """Shared auth/CSRF-ish guard for scheduler endpoints: POST + bearer CRON_SECRET."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)
    expected = settings.CRON_SECRET
    if not expected:
        raise Http404("Cron endpoint is not configured.")
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected.encode()):
        return JsonResponse({"ok": False, "error": "Forbidden"}, status=403)
    return None


def _run_task(request, name, commands):
    guard = _task_guard(request)
    if guard:
        return guard
    out = StringIO()
    try:
        for command, args in commands:
            call_command(command, *args, stdout=out)
    except Exception as exc:  # noqa: BLE001 - report to caller and webhook
        detail = f"{command}: {exc}"
        _post_alert(name, detail)
        return JsonResponse({"ok": False, "task": name, "error": detail}, status=500)
    return JsonResponse({"ok": True, "task": name, "output": out.getvalue().strip().splitlines()})


@require_POST
def purge_expired_task(request):
    """Daily scheduler target: run `purge_expired_data`. POST + Bearer CRON_SECRET only."""
    return _run_task(request, "purge", [("purge_expired_data", ())])


@require_POST
def run_forecasts_task(request):
    """Monthly scheduler target: rebuild forecasts/recommendations from stored MarketRecords."""
    return _run_task(request, "run_forecasts", [("run_forecasts", ())])


@require_POST
def send_alerts_task(request):
    """Monthly scheduler target: SMS the latest run to opted-in farmers (idempotent per run)."""
    return _run_task(request, "send_alerts", [("send_alerts", ())])


@require_POST
def monthly_task(request):
    """Monthly scheduler target: run forecasts, then send alerts. Failures trigger ALERT_WEBHOOK_URL."""
    return _run_task(request, "monthly", [("run_forecasts", ()), ("send_alerts", ())])


@csrf_exempt
@require_POST
def twilio_status(request):
    """Twilio delivery-status callback: update SMSLog status/error from MessageSid."""
    if not ratelimit.allow(request, "sms_webhook"):
        return HttpResponse(status=429)
    if not settings.TWILIO_AUTH_TOKEN or not sms.valid_twilio_request(request):
        return HttpResponse(status=403)
    sid = request.POST.get("MessageSid", "")
    status = (request.POST.get("MessageStatus") or request.POST.get("SmsStatus") or "").strip().lower()
    error = (request.POST.get("ErrorMessage") or request.POST.get("ErrorCode") or "")[:1000]
    if sid and status:
        SMSLog.objects.filter(twilio_sid=sid).update(status=status, error=error)
    return HttpResponse(status=200)


@csrf_exempt
@require_POST
def twilio_inbound(request):
    """Twilio inbound SMS webhook: record STOP keywords as sms_consent=False."""
    if not ratelimit.allow(request, "sms_webhook"):
        return HttpResponse(status=429)
    if not settings.TWILIO_AUTH_TOKEN or not sms.valid_twilio_request(request):
        return HttpResponse(status=403)
    phone = normalise_phone(request.POST.get("From", "").split(":")[-1])
    body = (request.POST.get("Body") or "").strip().upper()
    if phone and body in {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"}:
        Farmer.objects.filter(phone=phone).update(sms_consent=False)
    return HttpResponse("<Response/>", content_type="text/xml")
