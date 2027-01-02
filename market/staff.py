"""Custom staff area: two-step sign-in, Owner-managed invites, farmer requests and crop-data review."""
import hashlib, hmac, math, secrets, tempfile, time
from datetime import date, timedelta
from decimal import Decimal
from functools import wraps
from io import StringIO
from pathlib import Path
from urllib.parse import urlencode

import pyotp
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import ratelimit
from .crop_profiles import load_profiles
from .districts import TN_DISTRICTS
from .growth_data import CROP_INFO, GROWTH_DATA_SOURCE, GROWTH_DAYS
from .models import (AdminInvite, Crop, DeletionRecord, Farmer, ForecastRun, MarketRecord,
                     PendingBatch, Recommendation, SMSLog, StaffProfile)

INVITE_HOURS = 48
ROLES = ("owner", "data")
MESSAGE_STATUSES = ("pending", "queued", "accepted", "sent", "delivered", "undelivered", "failed", "canceled")
MESSAGES_PER_PAGE = 25


def digest(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def new_secret() -> str:
    return pyotp.random_base32(length=32)


def _totp_value(secret: str, step: int) -> str:
    """The 6-digit TOTP code for a 30-second time step, using pyotp's RFC 6238 implementation."""
    return pyotp.TOTP(secret).generate_otp(int(step))


def totp_step(secret: str, code: str, last: int = 0):
    """Return the matching 30s time step (RFC 6238), or None. A used step is never accepted again."""
    code = (code or "").strip()
    if not (len(code) == 6 and code.isdigit()):
        return None
    totp = pyotp.TOTP(secret)
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        expected = totp.generate_otp(step)
        if step > last and hmac.compare_digest(expected, code):
            return step
    return None


def _safe_next(request, target: str, user) -> str:
    """Where to go after sign-in: inside the staff/admin area only, never another site."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return "/staff/"
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        return "/staff/"
    if target.startswith("/admin/") and not user.is_superuser:
        return "/staff/"
    return target if target.startswith(("/staff/", "/admin/")) else "/staff/"


def _mfa_ok(request, p) -> bool:
    """Signed in, active, has a staff profile, and this session passed the authenticator step as this user."""
    return bool(request.user.is_authenticated and request.user.is_active and p
                and request.session.get("mfa") == request.user.pk)


def staff_only(owner=False):
    def wrap(view):
        @wraps(view)
        def inner(request, *a, **kw):
            p = StaffProfile.objects.filter(user_id=request.user.pk).first() if request.user.is_authenticated else None
            if not _mfa_ok(request, p):
                return redirect("/staff/login/")
            if owner and p.role != "owner":
                raise PermissionDenied("Only an Owner can use this page.")
            request.role = p.role
            return view(request, *a, **kw)
        return inner
    return wrap


def page(request, name, http_status=200, **ctx):
    return render(request, "market/staff.html", {"page": name, **ctx}, status=http_status)


def sign_in(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    if request.method == "GET" and request.user.is_authenticated:
        p = StaffProfile.objects.filter(user_id=request.user.pk).first()
        if _mfa_ok(request, p):
            return redirect(_safe_next(request, target, request.user))
    error, email = "", ""
    if request.method == "POST":
        if not ratelimit.allow(request, "staff_login"):
            return page(request, "login", http_status=429,
                        error="Too many sign-in attempts. Wait 15 minutes and try again.", email=email, next=target)
        email = request.POST.get("email", "").strip().lower()
        p = StaffProfile.objects.select_related("user").filter(user__username=email).first()
        if p and not (p.locked_until and p.locked_until > timezone.now()):
            user = authenticate(request, username=email, password=request.POST.get("password", ""))
            step = totp_step(p.totp_secret, request.POST.get("otp", ""), p.last_step) if user else None
            if step:
                p.last_step, p.failures, p.locked_until = step, 0, None
                p.save(update_fields=["last_step", "failures", "locked_until"])
                login(request, user)
                request.session["mfa"] = user.pk
                return redirect(_safe_next(request, target, user))
            p.failures += 1
            if p.failures >= 5:
                p.failures, p.locked_until = 0, timezone.now() + timedelta(minutes=15)
            p.save(update_fields=["failures", "locked_until"])
        error = "Sign-in failed. After 5 wrong tries an account locks for 15 minutes."
    return page(request, "login", error=error, email=email, next=target)


def sign_out(request):
    if request.method == "POST":
        logout(request)
    return redirect("/staff/login/")


def forgot_password(request):
    """Self-service password reset with the second factor: email + current authenticator code."""
    error = ""
    if request.method == "POST":
        if not ratelimit.allow(request, "staff_login"):
            return page(request, "forgot", http_status=429,
                        error="Too many attempts. Wait 15 minutes and try again.")
        email = request.POST.get("email", "").strip().lower()
        p = (StaffProfile.objects.select_related("user")
             .filter(user__username=email, user__is_active=True).first())
        locked = bool(p and p.locked_until and p.locked_until > timezone.now())
        step = totp_step(p.totp_secret, request.POST.get("otp", ""), p.last_step) if p and not locked else None
        try:
            if not step:
                raise ValidationError("Email or authenticator code is wrong.")
            password = request.POST.get("password", "")
            validate_password(password, p.user)
            p.user.set_password(password)
            p.user.save(update_fields=["password"])
            p.last_step, p.failures, p.locked_until = step, 0, None
            p.save(update_fields=["last_step", "failures", "locked_until"])
            return redirect("/staff/login/")
        except ValidationError as e:
            error = " ".join(e.messages)
    return page(request, "forgot", error=error)


JOIN_SESSION_KEYS = ("new_totp", "join_invite_pk", "join_email")


def _clear_join_session(request):
    for key in JOIN_SESSION_KEYS:
        request.session.pop(key, None)


@transaction.atomic
def join(request):
    if request.user.is_authenticated and request.session.get("mfa") == request.user.pk:
        return redirect("/staff/")
    error = ""
    stage = "code"
    email = ""
    secret = ""

    if request.method == "POST":
        d = request.POST
        if d.get("step") == "account":
            # Step 2: only reachable after a valid invite code + matching email in step 1.
            email = request.session.get("join_email", "")
            invite_pk = request.session.get("join_invite_pk")
            secret = request.session.get("new_totp", "")
            inv = None
            if secret and invite_pk and email:
                inv = AdminInvite.objects.select_for_update().filter(
                    pk=invite_pk, email=email, used_at=None, expires_at__gt=timezone.now()).first()
            if not inv or not secret or User.objects.filter(username=email).exists():
                _clear_join_session(request)
                error = "Invite code or email is not valid."
            else:
                stage = "account"
                try:
                    step = totp_step(secret, d.get("otp", ""))
                    if not step:
                        raise ValidationError("Authenticator code is wrong.")
                    password = d.get("password", "")
                    validate_password(password, User(username=email, email=email))
                    owner = inv.role == "owner"
                    user = User.objects.create_user(email, email, password, is_staff=owner, is_superuser=owner)
                    StaffProfile.objects.create(user=user, role=inv.role, totp_secret=secret, last_step=step)
                    inv.used_at, inv.email = timezone.now(), ""
                    inv.save(update_fields=["used_at", "email"])
                    _clear_join_session(request)
                    return redirect("/staff/login/")
                except ValidationError as e:
                    error = " ".join(e.messages)
        else:
            # Step 1: validate the invite code and bound email before revealing the authenticator key.
            email = d.get("email", "").strip().lower()
            inv = AdminInvite.objects.select_for_update().filter(
                code_hash=digest(d.get("code", "").strip()), email=email,
                used_at=None, expires_at__gt=timezone.now()).first()
            try:
                try:
                    validate_email(email)
                except ValidationError:
                    raise ValidationError("Enter a valid email address.")
                if not inv or User.objects.filter(username=email).exists():
                    raise ValidationError("Invite code or email is not valid.")
                secret = new_secret()
                request.session["new_totp"] = secret
                request.session["join_invite_pk"] = inv.pk
                request.session["join_email"] = email
                stage = "account"
            except ValidationError as e:
                _clear_join_session(request)
                error = " ".join(e.messages)
    else:
        # Reloading step 2 is fine, but the key is only shown when a valid invite is still pending.
        invite_pk = request.session.get("join_invite_pk")
        email = request.session.get("join_email", "")
        secret = request.session.get("new_totp", "")
        if secret and invite_pk and email and AdminInvite.objects.filter(
                pk=invite_pk, email=email, used_at=None, expires_at__gt=timezone.now()).exists():
            stage = "account"
        else:
            _clear_join_session(request)
            email = secret = ""

    return page(request, "join", error=error, stage=stage, email=email, secret=secret)


@staff_only()
def home(request):
    pending = PendingBatch.objects.filter(status="pending").count()
    run = ForecastRun.objects.first()
    stats = {
        "run": run,
        "pending": pending,
        "crop_count": Crop.objects.filter(is_forecastable=True).count(),
        "pick_count": Recommendation.objects.filter(run=run).count() if run else 0,
    }
    if request.role == "owner":
        active = Farmer.objects.filter(is_active=True)
        messages = SMSLog.objects.all()
        stats.update({
            "farmers_total": Farmer.objects.count(),
            "farmers_active": active.count(),
            "farmers_sms": active.filter(sms_consent=True).count(),
            "messages_total": messages.count(),
            "messages_issue": messages.filter(status__in=("failed", "undelivered")).count(),
            "last_message_at": messages.order_by("-sent_at").values_list("sent_at", flat=True).first(),
        })
    return page(request, "home", pending=pending, stats=stats,
                retention_days=settings.SMS_RETENTION_DAYS)


@staff_only(owner=True)
def messages(request):
    """Owner-only message history. Phone numbers are masked here; full details stay in /admin/."""
    logs = SMSLog.objects.select_related("farmer", "run").order_by("-sent_at")
    status = request.GET.get("status", "")
    if status not in MESSAGE_STATUSES:
        status = ""
    if status:
        logs = logs.filter(status=status)
    district = request.GET.get("district", "")
    if district not in TN_DISTRICTS:
        district = ""
    if district:
        logs = logs.filter(farmer__district=district)
    paginator = Paginator(logs, MESSAGES_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page"))
    counts = {row["status"]: row["n"] for row in SMSLog.objects.values("status").annotate(n=Count("id"))}
    summary = {
        "total": sum(counts.values()),
        "sent": counts.get("sent", 0) + counts.get("delivered", 0),
        "pending": counts.get("pending", 0) + counts.get("queued", 0) + counts.get("accepted", 0),
        "issue": counts.get("failed", 0) + counts.get("undelivered", 0),
    }
    return page(request, "messages", page_obj=page_obj, status=status, district=district,
                statuses=MESSAGE_STATUSES, districts=TN_DISTRICTS, summary=summary,
                retention_days=settings.SMS_RETENTION_DAYS)


@staff_only(owner=True)
def admins(request):
    code, error, message = "", "", ""
    now = timezone.now()
    # Unused invites past their expiry can no longer work; remove them (and their email) now.
    AdminInvite.objects.filter(used_at__isnull=True, expires_at__lte=now).delete()
    if request.method == "POST":
        d = request.POST
        if d.get("remove"):
            if d.get("confirm") != "yes":
                error = "Tick the confirmation box before removing an admin."
            else:
                target = get_object_or_404(StaffProfile.objects.select_related("user"), pk=d["remove"])
                remove_admin(request, target)
                return redirect("/staff/admins/?removed=1")
        elif d.get("email"):
            email, role = d["email"].strip().lower(), d.get("role", "")
            if role not in ROLES:
                error = "Choose a role."
            else:
                try:
                    validate_email(email)
                except ValidationError:
                    error = "Enter a valid email address."
                else:
                    if User.objects.filter(username=email).exists():
                        error = "An account with this email already exists."
                    else:
                        with transaction.atomic():
                            # Only the newest unused invite for an email stays valid.
                            AdminInvite.objects.filter(used_at__isnull=True, email=email).delete()
                            code = secrets.token_urlsafe(16)
                            AdminInvite.objects.create(
                                code_hash=digest(code), email=email, role=role, created_by=request.user,
                                expires_at=now + timedelta(hours=INVITE_HOURS))
                        message = f"Invite created for {email}. It works once and expires in {INVITE_HOURS} hours."
    confirm_remove = None
    remove_pk = request.GET.get("remove", "")
    if remove_pk.isdigit():
        confirm_remove = (StaffProfile.objects.select_related("user")
                          .filter(pk=int(remove_pk)).exclude(user=request.user).first())
    if request.GET.get("removed") == "1":
        message = "Admin removed. Their account now holds no personal details."
    return page(request, "admins", code=code, error=error, message=message, people=StaffProfile.objects.select_related("user"),
                invites=AdminInvite.objects.filter(used_at__isnull=True, expires_at__gt=now).select_related("created_by"),
                confirm_remove=confirm_remove, invite_hours=INVITE_HOURS)


@transaction.atomic
def remove_admin(request, p):
    """Disable an admin, erase their account details, and leave a no-PII audit row.

    Blocked for your own account; a sole Owner can never be removed.
    """
    if p.user_id == request.user.pk:
        raise PermissionDenied("You cannot remove your own account.")
    if p.role == "owner" and StaffProfile.objects.filter(role="owner").count() <= 1:
        raise PermissionDenied("At least one Owner must remain.")
    u = p.user
    u.username, u.email, u.first_name, u.last_name = f"removed-{u.pk}", "", "", ""
    u.is_active = u.is_staff = u.is_superuser = False
    u.set_unusable_password()            # also invalidates any existing sessions for this user
    u.save()
    p.delete()
    DeletionRecord.objects.create(kind="admin", reason="removed by owner", by=request.user)


@staff_only(owner=True)
def farmers(request):
    message = error = ""
    if request.method == "POST":
        d = request.POST
        digits = "".join(c for c in d.get("phone", "") if c.isdigit())
        f = Farmer.objects.filter(phone__endswith=digits[-10:]).first() if len(digits) >= 10 else None
        if not f:
            error = "No registered farmer has that mobile number. Check the number and try again."
        elif d.get("confirm") != "yes":
            error = "Tick the confirmation box to say you have verified this request."
        elif d.get("action") == "delete":
            f.delete()                  # cascades to SMS logs and crop choices
            DeletionRecord.objects.create(kind="farmer", reason="user request", by=request.user)
            message = "Farmer deleted, together with all SMS logs and crop choices."
        elif d.get("action") == "stop":
            f.sms_consent = False
            f.save(update_fields=["sms_consent"])
            message = "SMS alerts stopped. The farmer's account is kept."
        else:
            error = "Choose Stop SMS or Delete all data."
    return page(request, "farmers", message=message, error=error, retention_days=settings.SMS_RETENTION_DAYS)


def stage(request, rows, source, dropped=None):
    batch = PendingBatch.objects.create(source=source[:200], rows=rows, dropped=dropped or {},
                                        created_by=request.user)
    return redirect(f"/staff/data/{batch.pk}/")


def manual_row(d):
    """Validate one hand-entered crop record. Returns [crop, district, 'YYYY-MM-DD', qty, price]."""
    crop, district = d.get("crop", ""), d.get("district", "")
    if crop not in GROWTH_DAYS:
        raise ValueError("Choose a crop from the list.")
    if district not in TN_DISTRICTS:
        raise ValueError("Choose a Tamil Nadu district from the list.")
    month_raw = (d.get("month") or "").strip()
    try:
        month = date.fromisoformat(month_raw + "-01") if len(month_raw) == 7 else None
    except ValueError:
        month = None
    if month is None:
        raise ValueError("Choose the month (YYYY-MM).")
    if month >= date.today().replace(day=1):
        raise ValueError("Only completed months can be entered; the current month is still incomplete.")
    try:
        qty, price = float(d.get("qty", "")), float(d.get("price", ""))
    except (TypeError, ValueError):
        raise ValueError("Arrivals and modal price must be numbers.")
    if not (math.isfinite(qty) and math.isfinite(price)):
        raise ValueError("Arrivals and modal price must be numbers.")
    if not 0 < qty < 1e9:
        raise ValueError("Arrivals must be more than 0 and less than 1,000,000,000 tonnes.")
    if not 0 < price < 1e7:
        raise ValueError("Modal price must be more than 0 and less than 10,000,000 Rs/quintal.")
    return [crop, district, month.isoformat(), qty, price]


@staff_only()
def data(request):
    error, manual = "", {}
    if request.method == "POST":
        d = request.POST
        try:
            if d.get("manual"):
                manual = {k: d.get(k, "") for k in ("crop", "district", "month", "qty", "price")}
                return stage(request, [manual_row(d)], "manual entry")
            f = request.FILES.get("file")
            if not f:
                raise ValueError("Choose a CSV file to upload.")
            if not f.name.lower().endswith(".csv"):
                raise ValueError("Upload a .csv file exported from AgMarknet.")
            if f.size == 0:
                raise ValueError("The uploaded file is empty.")
            if f.size > 4_000_000:
                raise ValueError("File is over 4 MB. Split it into smaller files.")
            from scripts.clean_data import clean
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "upload.csv"
                path.write_bytes(f.read())
                out, dropped, _ = clean([path])
            reasons = dropped["reason"].value_counts().to_dict() if len(dropped) else {}
            if out.empty:
                detail = "; ".join(f"{reason} ({n})" for reason, n in reasons.items())
                raise ValueError("No usable rows after cleaning." + (f" Dropped: {detail}." if detail else ""))
            rows = [[r.commodity, r.district, str(r.month.date()), float(r.arrival_qty_mt),
                     float(r.modal_price_rs_per_quintal)] for r in out.itertuples()]
            return stage(request, rows, Path(f.name).name, reasons)
        except (Exception, SystemExit) as e:    # clean_data.py calls sys.exit for bad layouts
            error = f"Could not process: {e.code if isinstance(e, SystemExit) else e}"
    message = ""
    approved, rejected = request.GET.get("approved", ""), request.GET.get("rejected", "")
    if approved.isdigit():
        message = (f"Batch #{approved} approved and saved to the crop database. "
                   "Press Run forecasts now to update forecasts and picks.")
    elif rejected.isdigit():
        message = f"Batch #{rejected} rejected. Nothing in the crop database was changed."
    if request.GET.get("forecast") == "1":
        run = ForecastRun.objects.first()
        if run:
            picks = Recommendation.objects.filter(run=run).count()
            message = (f"Forecasts refreshed. Latest run uses data through "
                       f"{run.data_through:%b %Y} and has {picks} pick{'' if picks == 1 else 's'}.")
        else:
            message = "Forecasts refreshed."
    forecast_error = request.GET.get("forecast_error", "")[:500]
    if forecast_error:
        error = f"Forecast run failed: {forecast_error}"
    batches = PendingBatch.objects.filter(status="pending").select_related("created_by").defer("rows")
    recent = (PendingBatch.objects.exclude(status="pending").select_related("created_by", "reviewed_by")
              .defer("rows")[:10])
    latest_month = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    return page(request, "data", error=error, message=message, manual=manual, crops=sorted(GROWTH_DAYS),
                districts=TN_DISTRICTS, batches=batches, recent=recent, latest_month=latest_month)


@staff_only()
@require_POST
def run_forecasts_now(request):
    """Run the forecast pipeline from the staff Crop data page."""
    out = StringIO()
    try:
        call_command("run_forecasts", workers=1, stdout=out)
    except Exception as exc:  # noqa: BLE001 - show the error to the admin
        return redirect("/staff/data/?" + urlencode({"forecast_error": str(exc)[:500]}))
    return redirect("/staff/data/?forecast=1")


@staff_only()
@transaction.atomic
def review(request, pk):
    b = (PendingBatch.objects.select_for_update().select_related("created_by")
         .filter(pk=pk, status="pending").first())
    if b is None:
        # Already decided (or never existed): do not apply the same batch twice.
        return redirect("/staff/data/")
    error = ""
    if request.method == "POST":
        decision = request.POST.get("decision")
        if decision == "approve":
            unknown = sorted({r[0] for r in b.rows} - set(GROWTH_DAYS))
            if unknown:
                error = "Cannot approve: no growth-days entry for " + ", ".join(unknown)
            else:
                crops = {}
                for name in sorted({r[0] for r in b.rows}):
                    _, en, ta = CROP_INFO.get(name, (None, name, ""))
                    crops[name], _ = Crop.objects.get_or_create(name=name, defaults={
                        "display_name": en, "display_name_ta": ta, "avg_growth_days": GROWTH_DAYS[name],
                        "growth_data_source": GROWTH_DATA_SOURCE})
                for name, district, month, qty, price in b.rows:
                    MarketRecord.objects.update_or_create(
                        crop=crops[name], district=district, month=date.fromisoformat(month),
                        defaults={"arrival_qty_mt": Decimal(str(round(float(qty), 2))),
                                  "modal_price": Decimal(str(round(float(price), 2)))})
                load_profiles(out=lambda *_: None)
                b.status, b.reviewed_by, b.reviewed_at = "approved", request.user, timezone.now()
                b.save(update_fields=["status", "reviewed_by", "reviewed_at"])
                return redirect(f"/staff/data/?approved={b.pk}")
        elif decision == "reject":
            b.status, b.reviewed_by, b.reviewed_at = "rejected", request.user, timezone.now()
            b.save(update_fields=["status", "reviewed_by", "reviewed_at"])
            return redirect(f"/staff/data/?rejected={b.pk}")
        else:
            error = "Choose Approve or Reject."
    existing = set(MarketRecord.objects.values_list("crop__name", "district", "month"))
    overwrites = sum((r[0], r[1], date.fromisoformat(r[2])) in existing for r in b.rows)
    sample = [[r[0], r[1], str(r[2])[:7], r[3], r[4]] for r in b.rows[:100]]
    return page(request, "review", batch=b, sample=sample, overwrites=overwrites, error=error)
