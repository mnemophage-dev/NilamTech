import hmac
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_GET
from django.views.generic import FormView, TemplateView

from . import chatbot
from .districts import TN_DISTRICTS
from .forms import DataRequestForm, FarmerRegistrationForm
from .models import TERMS_VERSION, Crop, CropSoil, DeletionRecord, Farmer, ForecastRun
from .picks import STATE_LABEL, districts_with_forecasts, picks_for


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

    def form_valid(self, form):
        if not Farmer.objects.filter(phone=form.cleaned_data["phone"]).exists():
            form.save()      # also stamps the terms version/time and saves the crops M2M
        return super().form_valid(form)


class RegisteredView(TemplateView):
    template_name = "market/registered.html"


class DataRequestView(FormView):
    """Public self-service: stop SMS or delete a farmer account immediately, without contacting the team.

    There is no login or OTP, so the response never says whether a number is registered; the same
    confirmation is shown either way.
    """
    template_name = "market/data_request.html"
    form_class = DataRequestForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["done"] = self.request.GET.get("done", "")
        return ctx

    def form_valid(self, form):
        phone = form.cleaned_data["phone"]
        action = form.cleaned_data["action"]
        farmer = Farmer.objects.filter(phone=phone).first()
        if farmer:
            if action == "stop":
                farmer.sms_consent = False
                farmer.save(update_fields=["sms_consent"])
            else:
                with transaction.atomic():
                    farmer.delete()      # cascades to crop choices and SMS logs
                    DeletionRecord.objects.create(kind="farmer", reason="self-service", by=None)
        return redirect(reverse("market:data_request") + "?done=" + action)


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

    def get(self, request, *args, **kwargs):
        question = request.GET.get("q", "").strip()
        return self._page(question)

    def post(self, request, *args, **kwargs):
        question = request.POST.get("message", "").strip()
        result = chatbot.answer(question)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse(result)
        return self._page(question, result)

    def _page(self, question, result=None):
        context = {
            "welcome": chatbot.welcome(),
            "question": question,
            "result": result or (chatbot.answer(question) if question else chatbot.welcome()),
        }
        return render(self.request, self.template_name, context)


@require_GET
def purge_expired_task(request):
    """Scheduler target (Render Cron Job or external cron): run `purge_expired_data` once a day.

    Disabled (404) unless CRON_SECRET is set, and the caller must send
    ``Authorization: Bearer <CRON_SECRET>``. Returns a small JSON summary, never data rows.
    """
    expected = settings.CRON_SECRET
    if not expected:
        raise Http404("Cron endpoint is not configured.")
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), expected.encode()):
        return JsonResponse({"ok": False, "error": "Forbidden"}, status=403)
    out = StringIO()
    call_command("purge_expired_data", stdout=out)
    return JsonResponse({"ok": True, "output": out.getvalue().strip().splitlines()})
