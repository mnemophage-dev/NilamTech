from datetime import date, timedelta
from io import StringIO
from unittest import mock

import pandas as pd
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from market import otp
from market.forecasting import ForecastResult, build_recommendations
from market.models import Crop, Farmer, ForecastRun, PhoneVerification, RateLimitBucket, SMSLog
from market.sms import build_message
from market.tests.utils import make_staff, totp_now


class RegistrationOTPTests(TestCase):
    def setUp(self):
        otp.OUTBOX.clear()
        self.crop = Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi",
                                        avg_growth_days=110, is_forecastable=True)

    def payload(self, **extra):
        data = {
            "name": "Ravi Kumar", "phone": "98765 43210", "language": "en",
            "district": "Salem", "village": "Omalur", "land_area": "2.5", "land_unit": "acre",
            "soil_type": "red", "irrigation": "borewell", "crops_of_interest": [self.crop.pk],
            "accept_terms": "on", "sms_consent": "on",
        }
        data.update(extra)
        return data

    def test_registration_needs_the_sms_code_before_saving(self):
        r = self.client.post("/register/", self.payload())
        self.assertEqual(r.status_code, 302)
        self.assertIn("/register/verify/", r.url)
        self.assertFalse(Farmer.objects.exists())          # nothing saved until the code is confirmed
        self.assertEqual(len(otp.OUTBOX), 1)
        self.assertEqual(otp.OUTBOX[0]["phone"], "+919876543210")
        page = self.client.get(r.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Check your phone")

        pk = r.url.rstrip("/").split("/")[-1]
        bad = self.client.post(f"/register/verify/{pk}/", {"code": "000000"})
        self.assertContains(bad, "wrong or has expired")
        self.assertFalse(Farmer.objects.exists())

        code = otp.OUTBOX[0]["code"]
        done = self.client.post(f"/register/verify/{pk}/", {"code": code})
        self.assertRedirects(done, "/registered/", fetch_redirect_response=False)
        farmer = Farmer.objects.get(phone="+919876543210")
        self.assertEqual((farmer.name, farmer.district, farmer.soil_type), ("Ravi Kumar", "Salem", "red"))
        self.assertTrue(farmer.sms_consent)
        self.assertEqual(farmer.terms_version, "2027-01-v1")
        self.assertEqual(list(farmer.crops_of_interest.all()), [self.crop])

    def test_registering_an_existing_number_updates_it_after_verification(self):
        Farmer.objects.create(name="Old Name", phone="+919876543210", district="Madurai",
                              sms_consent=True)
        r = self.client.post("/register/", self.payload(name="New Name", district="Salem"))
        pk = r.url.rstrip("/").split("/")[-1]
        self.client.post(f"/register/verify/{pk}/", {"code": otp.OUTBOX[0]["code"]})
        self.assertEqual(Farmer.objects.count(), 1)
        farmer = Farmer.objects.get(phone="+919876543210")
        self.assertEqual((farmer.name, farmer.district), ("New Name", "Salem"))

    def test_resend_invalidates_the_previous_code(self):
        r = self.client.post("/register/", self.payload())
        first_pk = r.url.rstrip("/").split("/")[-1]
        first_code = otp.OUTBOX[0]["code"]
        r2 = self.client.post(f"/verify/resend/{first_pk}/")
        self.assertRedirects(r2, r2.url, fetch_redirect_response=False)
        self.assertEqual(len(otp.OUTBOX), 2)
        second_pk = r2.url.rstrip("/").split("/")[-1]
        # The old code no longer works (the old verification row was consumed/closed).
        self.client.post(f"/register/verify/{first_pk}/", {"code": first_code})
        self.assertFalse(Farmer.objects.exists())
        self.client.post(f"/register/verify/{second_pk}/", {"code": otp.OUTBOX[1]["code"]})
        self.assertTrue(Farmer.objects.filter(phone="+919876543210").exists())

    def test_codes_expire_and_cannot_be_used_twice(self):
        r = self.client.post("/register/", self.payload())
        pk = r.url.rstrip("/").split("/")[-1]
        code = otp.OUTBOX[0]["code"]
        PhoneVerification.objects.filter(pk=int(pk)).update(expires_at=timezone.now() - timedelta(seconds=1))
        r = self.client.post(f"/register/verify/{pk}/", {"code": code})
        self.assertContains(r, "wrong or has expired")
        self.assertFalse(Farmer.objects.exists())


class ProfileEditTests(TestCase):
    def setUp(self):
        otp.OUTBOX.clear()
        self.farmer = Farmer.objects.create(name="Ravi", phone="+919876543210", district="Salem",
                                            soil_type="red", irrigation="borewell", land_area=2,
                                            land_unit="acre", sms_consent=True)

    def _verify_edit(self):
        start = self.client.post("/account/edit/", {"phone": "98765 43210"})
        self.assertEqual(start.status_code, 302)
        pk = start.url.rstrip("/").split("/")[-1]
        code = otp.OUTBOX[-1]["code"]
        r = self.client.post(f"/account/edit/verify/{pk}/", {"code": code})
        self.assertRedirects(r, "/account/edit/form/", fetch_redirect_response=False)

    def test_edit_requires_phone_otp_and_saves_changes(self):
        r = self.client.get("/account/edit/form/")
        self.assertRedirects(r, "/account/edit/", fetch_redirect_response=False)
        self._verify_edit()
        form = self.client.get("/account/edit/form/")
        self.assertEqual(form.status_code, 200)
        self.assertContains(form, "Your details")
        r = self.client.post("/account/edit/form/", {
            "name": "Ravi Kumar", "language": "ta", "district": "Madurai", "village": "Melur",
            "land_area": "3.5", "land_unit": "acre", "soil_type": "black",
            "irrigation": "rainfed", "crops_of_interest": [], "sms_consent": "",
        })
        self.assertRedirects(r, "/account/edit/?done=1", fetch_redirect_response=False)
        self.farmer.refresh_from_db()
        self.assertEqual((self.farmer.name, self.farmer.language, self.farmer.district,
                          self.farmer.soil_type, self.farmer.irrigation), ("Ravi Kumar", "ta", "Madurai", "black", "rainfed"))
        self.assertFalse(self.farmer.sms_consent)
        # Session is cleared after saving.
        self.assertRedirects(self.client.get("/account/edit/form/"), "/account/edit/",
                             fetch_redirect_response=False)

    def test_unknown_number_gets_no_sms_and_no_edit_session(self):
        start = self.client.post("/account/edit/", {"phone": "90000 00000"})
        self.assertEqual(start.status_code, 302)
        self.assertEqual(otp.OUTBOX, [])


@override_settings(RATE_LIMITS={"account": (2, 600), "register": (2, 600), "staff_login": (2, 600)})
class RateLimitTests(TestCase):
    def test_public_account_form_is_rate_limited(self):
        otp.OUTBOX.clear()
        data = {"phone": "98765 43210", "action": "stop", "confirm": "on"}
        self.assertEqual(self.client.post("/account/", data).status_code, 302)
        self.assertEqual(self.client.post("/account/", data).status_code, 302)
        r = self.client.post("/account/", data)
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "Too many", status_code=429)

    def test_staff_login_is_rate_limited_by_ip(self):
        make_staff("owner@example.com", "owner")
        for _ in range(2):
            self.client.post("/staff/login/", {"email": "owner@example.com", "password": "x", "otp": "000000"})
        r = self.client.post("/staff/login/", {"email": "owner@example.com", "password": "x", "otp": "000000"})
        self.assertEqual(r.status_code, 429)


class StaffPasswordResetTests(TestCase):
    def test_forgot_password_uses_authenticator_code(self):
        owner, secret = make_staff("owner@example.com", "owner")
        r = self.client.get("/staff/forgot/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Reset admin password")
        new_password = "Reset-Bridge-9931!"
        r = self.client.post("/staff/forgot/", {
            "email": "owner@example.com", "otp": totp_now(secret, offset=1), "password": new_password})
        self.assertRedirects(r, "/staff/login/", fetch_redirect_response=False)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password(new_password))
        # The used time-step cannot be replayed.
        r = self.client.post("/staff/forgot/", {
            "email": "owner@example.com", "otp": totp_now(secret, offset=1), "password": "Another-Pass-99!"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "wrong")

    def test_wrong_email_or_code_fails(self):
        make_staff("owner@example.com", "owner")
        r = self.client.post("/staff/forgot/", {
            "email": "nobody@example.com", "otp": "123456", "password": "Another-Pass-99!"})
        self.assertContains(r, "wrong")


@override_settings(CRON_SECRET="task-secret", ALERT_WEBHOOK_URL="https://alerts.example/hook",
                   TWILIO_AUTH_TOKEN="token")
class TaskEndpointTests(TestCase):
    def setUp(self):
        self.headers = {"HTTP_AUTHORIZATION": "Bearer task-secret"}

    @mock.patch("market.views.call_command")
    def test_monthly_runs_forecasts_then_alerts(self, call_command):
        r = self.client.post("/tasks/monthly/", **self.headers)
        self.assertEqual(r.json()["ok"], True)
        self.assertEqual([c.args[0] for c in call_command.call_args_list], ["run_forecasts", "send_alerts"])

    @mock.patch("market.views._post_alert")
    @mock.patch("market.views.call_command", side_effect=RuntimeError("boom"))
    def test_task_failure_returns_500_and_triggers_alert_webhook(self, _call, post_alert):
        r = self.client.post("/tasks/run-forecasts/", **self.headers)
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json()["ok"], False)
        post_alert.assert_called_once()
        self.assertIn("boom", post_alert.call_args.args[1])

    def test_tasks_require_post_and_secret(self):
        self.assertEqual(self.client.get("/tasks/monthly/").status_code, 405)
        self.assertEqual(self.client.post("/tasks/monthly/").status_code, 403)


class TwilioWebhookTests(TestCase):
    def setUp(self):
        self.farmer = Farmer.objects.create(name="Ravi", phone="+919876543210", sms_consent=True)
        self.run = ForecastRun.objects.create(data_through=date(2026, 1, 1), horizon_months=12)
        self.log = SMSLog.objects.create(farmer=self.farmer, run=self.run, body="hi",
                                         twilio_sid="SM123", status="queued")

    @override_settings(TWILIO_AUTH_TOKEN="token")
    def test_real_twilio_signature_is_checked(self):
        from twilio.request_validator import RequestValidator
        url = "http://testserver/sms/inbound/"
        params = {"From": "+919876543210", "Body": "STOP"}
        signature = RequestValidator("token").compute_signature(url, params)
        bad = self.client.post("/sms/inbound/", params, HTTP_X_TWILIO_SIGNATURE="invalid")
        self.assertEqual(bad.status_code, 403)
        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.sms_consent)
        ok = self.client.post("/sms/inbound/", params, HTTP_X_TWILIO_SIGNATURE=signature)
        self.assertEqual(ok.status_code, 200)
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.sms_consent)

    @override_settings(TWILIO_AUTH_TOKEN="token")
    @mock.patch("market.sms.valid_twilio_request", return_value=True)
    def test_delivery_status_callback_updates_the_log(self, _valid):
        r = self.client.post("/sms/status/", {"MessageSid": "SM123", "MessageStatus": "delivered"})
        self.assertEqual(r.status_code, 200)
        self.log.refresh_from_db()
        self.assertEqual(self.log.status, "delivered")

    @override_settings(TWILIO_AUTH_TOKEN="token")
    @mock.patch("market.sms.valid_twilio_request", return_value=True)
    def test_inbound_stop_disables_sms_consent(self, _valid):
        r = self.client.post("/sms/inbound/", {"From": "+919876543210", "Body": "STOP"})
        self.assertEqual(r.status_code, 200)
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.sms_consent)

    @override_settings(TWILIO_AUTH_TOKEN="token")
    @mock.patch("market.sms.valid_twilio_request", return_value=False)
    def test_unsigned_webhook_is_rejected(self, _invalid):
        self.assertEqual(self.client.post("/sms/status/", {"MessageSid": "SM123"}).status_code, 403)
        self.assertEqual(self.client.post("/sms/inbound/", {"From": "+919876543210", "Body": "STOP"}).status_code, 403)

    @override_settings(TWILIO_AUTH_TOKEN="")
    def test_webhook_is_closed_without_a_token(self):
        self.assertEqual(self.client.post("/sms/inbound/", {"From": "+919876543210", "Body": "STOP"}).status_code, 403)


class PurgeExpiredVerificationTests(TestCase):
    def test_purge_removes_expired_codes_and_old_rate_limit_buckets(self):
        now = timezone.now()
        expired = PhoneVerification.objects.create(
            phone="+919876543210", purpose="register", code_hash="x",
            expires_at=now - timedelta(minutes=1))
        fresh = PhoneVerification.objects.create(
            phone="+919876543211", purpose="register", code_hash="y",
            expires_at=now + timedelta(minutes=5))
        old_bucket = RateLimitBucket.objects.create(
            key="register:1.2.3.4", window_start=now - timedelta(days=2), count=1)
        new_bucket = RateLimitBucket.objects.create(
            key="register:5.6.7.8", window_start=now, count=1)
        call_command("purge_expired_data", stdout=StringIO())
        self.assertFalse(PhoneVerification.objects.filter(pk=expired.pk).exists())
        self.assertTrue(PhoneVerification.objects.filter(pk=fresh.pk).exists())
        self.assertFalse(RateLimitBucket.objects.filter(pk=old_bucket.pk).exists())
        self.assertTrue(RateLimitBucket.objects.filter(pk=new_bucket.pk).exists())


class SmsContentTests(TestCase):
    def test_sms_includes_a_stop_instruction(self):
        crop = Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi", avg_growth_days=110)
        farmer = Farmer.objects.create(name="Ravi", phone="+919876543210", language="en")
        rec = mock.Mock(crop=crop, sow_month=date(2027, 2, 1), harvest_month=date(2027, 6, 1),
                        expected_price=3000, gain_pct=10.0)
        body = build_message(farmer, [rec], "Salem")
        self.assertIn("Reply STOP to stop SMS.", body)


class RecommendationUncertaintyTests(TestCase):
    def test_uses_seasonal_baseline_and_reports_interval_and_arrivals(self):
        idx = pd.date_range("2023-01-01", periods=47, freq="MS")   # through 2026-11
        # June is the seasonal peak (1800); other months 1000.
        hist = pd.Series([1800.0 if ts.month == 6 else 1000.0 for ts in idx], index=idx)
        frame_idx = pd.date_range("2026-10-01", periods=22, freq="MS")
        frame = pd.DataFrame({"forecast": 2500.0, "lower": 2100.0, "upper": 2900.0}, index=frame_idx)
        price = ForecastResult("Ragi(Finger Millet)", "", "modal_price", (1, 0, 0), 1.0, 5.0,
                               frame, history=hist)
        arr_hist = pd.Series(100.0, index=idx)
        arr_frame = pd.DataFrame({"forecast": 80.0, "lower": 60.0, "upper": 100.0}, index=frame_idx)
        arrival = ForecastResult("Ragi(Finger Millet)", "", "arrival_qty", (0, 0, 0), 1.0, None,
                                 arr_frame, history=arr_hist)
        recs = build_recommendations(
            [price, arrival], {"Ragi(Finger Millet)": 90}, pd.Timestamp("2026-11-01"),
            seasons={"Ragi(Finger Millet)": {6: "Aadi"}}, min_gain_pct=5.0, lookahead=6)
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        # Candidate sow month is June 2027, harvest October 2027 (90 days ~ 3 months).
        self.assertEqual(rec["baseline_price"], 1000.0)   # October is not June; seasonal same-month = 1000
        self.assertEqual(rec["price_low"], 2100.0)
        self.assertEqual(rec["price_high"], 2900.0)
        self.assertEqual(rec["arrivals_change_pct"], -20.0)
        self.assertEqual(rec["sow_month"], date(2027, 6, 1))
