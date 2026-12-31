from datetime import date, timedelta
from io import StringIO

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from market import otp
from market.models import AdminInvite, Crop, DeletionRecord, Farmer, ForecastRun, PhoneVerification, SMSLog
from market.tests.utils import make_staff, signed_in_client


class FarmerRequestTests(TestCase):
    def setUp(self):
        self.owner, _ = make_staff("owner@example.com", "owner")
        self.client = signed_in_client(self.owner)
        self.farmer = Farmer.objects.create(name="Ravi Kumar", phone="+919876543210", sms_consent=True)
        self.run = ForecastRun.objects.create(data_through=date(2026, 1, 1), horizon_months=12)
        self.log = SMSLog.objects.create(farmer=self.farmer, run=self.run, body="Plant ragi.", status="sent")

    def test_stop_sms_keeps_the_account(self):
        r = self.client.post("/staff/farmers/", {"phone": "98765 43210", "action": "stop", "confirm": "yes"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "SMS alerts stopped")
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.sms_consent)
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())

    def test_delete_removes_farmer_and_messages_and_records_audit_without_pii(self):
        r = self.client.post("/staff/farmers/", {"phone": "+91 98765 43210", "action": "delete", "confirm": "yes"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Farmer deleted")
        self.assertFalse(Farmer.objects.exists())
        self.assertFalse(SMSLog.objects.exists())
        record = DeletionRecord.objects.get(kind="farmer")
        self.assertEqual((record.reason, record.by), ("user request", self.owner))
        text = " ".join(str(v) for v in DeletionRecord.objects.values().get(pk=record.pk).values())
        self.assertNotIn("9876543210", text)
        self.assertNotIn("Ravi", text)

    def test_delete_needs_confirmation_and_a_known_number(self):
        r = self.client.post("/staff/farmers/", {"phone": "98765 43210", "action": "delete"})
        self.assertContains(r, "Tick the confirmation box")
        self.assertTrue(Farmer.objects.exists())
        r = self.client.post("/staff/farmers/", {"phone": "90000 00000", "action": "delete", "confirm": "yes"})
        self.assertContains(r, "No registered farmer")
        self.assertTrue(Farmer.objects.exists())
        self.assertTrue(SMSLog.objects.exists())

    def test_only_owner_can_handle_farmer_requests(self):
        data_user, _ = make_staff("data@example.com", "data")
        c = signed_in_client(data_user)
        self.assertEqual(c.get("/staff/farmers/").status_code, 403)
        r = c.post("/staff/farmers/", {"phone": "98765 43210", "action": "delete", "confirm": "yes"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Farmer.objects.exists())


class SelfServiceDataRequestTests(TestCase):
    def setUp(self):
        otp.OUTBOX.clear()
        self.farmer = Farmer.objects.create(name="Ravi Kumar", phone="+919876543210", sms_consent=True)
        self.crop = Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi",
                                        avg_growth_days=110, is_forecastable=True)
        self.farmer.crops_of_interest.add(self.crop)
        self.run = ForecastRun.objects.create(data_through=date(2026, 1, 1), horizon_months=12)
        self.log = SMSLog.objects.create(farmer=self.farmer, run=self.run, body="Plant ragi.", status="sent")

    def _start(self, phone, action):
        return self.client.post("/account/", {"phone": phone, "action": action, "confirm": "on"})

    def _verify(self, start_response, phone="+919876543210", follow=True):
        pk = start_response.url.rstrip("/").split("/")[-1]
        code = [m["code"] for m in reversed(otp.OUTBOX) if m["phone"] == phone][0]
        return self.client.post(f"/account/verify/{pk}/", {"code": code}, follow=follow)

    def _request_deletion(self, phone="+91 98765 43210"):
        normalised = "+91" + "".join(c for c in phone if c.isdigit())[-10:]
        r = self._start(phone, "delete")
        return self._verify(r, normalised)

    def test_page_is_public_and_explains_self_service(self):
        r = self.client.get("/account/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Stop messages or delete your data")
        self.assertContains(r, "You do not need to contact the NilamTech team")
        self.assertContains(r, "14 days")
        self.assertContains(r, 'name="phone"')
        self.assertContains(r, 'name="action"')
        self.assertContains(r, 'name="confirm"')
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())

    def test_stop_requires_phone_otp_then_keeps_the_account(self):
        start = self._start("98765 43210", "stop")
        self.assertEqual(start.status_code, 302)
        self.assertIn("/account/verify/", start.url)
        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.sms_consent)          # nothing changes before the code is entered
        r = self._verify(start)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "SMS alerts have been stopped")
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.sms_consent)
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertTrue(SMSLog.objects.filter(pk=self.log.pk).exists())
        self.assertFalse(DeletionRecord.objects.filter(kind="farmer").exists())

    def test_wrong_or_reused_code_changes_nothing(self):
        start = self._start("98765 43210", "stop")
        pk = start.url.rstrip("/").split("/")[-1]
        r = self.client.post(f"/account/verify/{pk}/", {"code": "000000"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "wrong or has expired")
        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.sms_consent)
        correct = [m["code"] for m in reversed(otp.OUTBOX) if m["phone"] == self.farmer.phone][0]
        self.client.post(f"/account/verify/{pk}/", {"code": correct})
        self.farmer.refresh_from_db()
        self.assertFalse(self.farmer.sms_consent)
        # Replaying the consumed code does nothing.
        self.farmer.sms_consent = True
        self.farmer.save(update_fields=["sms_consent"])
        self.client.post(f"/account/verify/{pk}/", {"code": correct})
        self.farmer.refresh_from_db()
        self.assertTrue(self.farmer.sms_consent)

    def test_delete_is_scheduled_for_14_days_and_stops_sms_now(self):
        before = timezone.now()
        r = self._request_deletion()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "scheduled to be deleted after 14 days")
        self.assertContains(r, "/account/recover/")
        self.farmer.refresh_from_db()
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertTrue(SMSLog.objects.filter(pk=self.log.pk).exists())
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())
        self.assertFalse(self.farmer.sms_consent)
        self.assertTrue(self.farmer.sms_consent_before_deletion)
        self.assertTrue(self.farmer.deletion_token)
        self.assertIsNotNone(self.farmer.deletion_requested_at)
        self.assertGreaterEqual(self.farmer.deletion_scheduled_for - before, timedelta(days=14))
        self.assertLessEqual(self.farmer.deletion_scheduled_for - before, timedelta(days=14, seconds=10))
        self.assertFalse(DeletionRecord.objects.exists())

    def test_recovery_link_keeps_the_account_and_restores_consent(self):
        self._request_deletion()
        self.farmer.refresh_from_db()
        url = f"/account/recover/{self.farmer.deletion_token}/"
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "This recovery link cancels the pending deletion")
        r = self.client.post(url, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Your account is kept")
        self.farmer.refresh_from_db()
        self.assertIsNone(self.farmer.deletion_requested_at)
        self.assertIsNone(self.farmer.deletion_scheduled_for)
        self.assertEqual(self.farmer.deletion_token, "")
        self.assertIsNone(self.farmer.sms_consent_before_deletion)
        self.assertTrue(self.farmer.sms_consent)
        call_command("purge_expired_data", stdout=StringIO())
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertFalse(DeletionRecord.objects.exists())

    def test_recovery_option_on_the_form_cancels_pending_deletion(self):
        self._request_deletion()
        otp.OUTBOX.clear()
        start = self._start("98765 43210", "recover")
        r = self._verify(start)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "it has been cancelled")
        self.farmer.refresh_from_db()
        self.assertIsNone(self.farmer.deletion_scheduled_for)
        self.assertEqual(self.farmer.deletion_token, "")
        self.assertTrue(self.farmer.sms_consent)

    def test_purge_deletes_accounts_after_the_14_day_period_with_no_pii_record(self):
        self._request_deletion()
        other = Farmer.objects.create(name="Kept Farmer", phone="+919000000001", sms_consent=True)
        Farmer.objects.filter(pk=self.farmer.pk).update(
            deletion_scheduled_for=timezone.now() - timedelta(seconds=1))
        call_command("purge_expired_data", stdout=StringIO())
        self.assertFalse(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertFalse(SMSLog.objects.filter(pk=self.log.pk).exists())
        self.assertTrue(Farmer.objects.filter(pk=other.pk).exists())
        self.assertTrue(Crop.objects.filter(pk=self.crop.pk).exists())
        record = DeletionRecord.objects.get(kind="farmer")
        self.assertEqual((record.reason, record.by), ("self-service", None))
        text = " ".join(str(v) for v in DeletionRecord.objects.values().get(pk=record.pk).values())
        self.assertNotIn("9876543210", text)
        self.assertNotIn("Ravi", text)

    def test_expired_recovery_link_is_rejected_and_dry_run_keeps_due_accounts(self):
        self._request_deletion()
        self.farmer.refresh_from_db()
        token = self.farmer.deletion_token
        Farmer.objects.filter(pk=self.farmer.pk).update(
            deletion_scheduled_for=timezone.now() - timedelta(seconds=1))
        url = f"/account/recover/{token}/"
        r = self.client.post(url)
        self.assertContains(r, "not valid or has expired")
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        call_command("purge_expired_data", "--dry-run", stdout=StringIO())
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertFalse(DeletionRecord.objects.exists())
        call_command("purge_expired_data", stdout=StringIO())
        self.assertFalse(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertTrue(DeletionRecord.objects.filter(kind="farmer").exists())

    def test_invalid_input_and_missing_confirmation_change_nothing(self):
        r = self.client.post("/account/", {"phone": "98765 43210", "action": "delete"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tick the confirmation box")
        self.assertTrue(Farmer.objects.exists())
        r = self.client.post("/account/", {"phone": "12345", "action": "delete", "confirm": "on"})
        self.assertContains(r, "Enter a valid mobile number")
        self.assertTrue(Farmer.objects.exists())

    def test_unknown_number_gets_the_same_verification_page_and_no_sms(self):
        otp.OUTBOX.clear()
        r = self._start("90000 00000", "delete")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/account/verify/", r.url)
        page = self.client.get(r.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Check your phone")
        self.assertEqual(otp.OUTBOX, [])                  # no SMS sent for an unknown number
        self.assertTrue(Farmer.objects.filter(pk=self.farmer.pk).exists())
        self.assertTrue(SMSLog.objects.exists())
        self.assertFalse(DeletionRecord.objects.exists())
        self.farmer.refresh_from_db()
        self.assertIsNone(self.farmer.deletion_scheduled_for)
        self.assertTrue(PhoneVerification.objects.filter(phone="+919000000000").exists())


class RetentionTests(TestCase):
    def setUp(self):
        self.owner, _ = make_staff("owner@example.com", "owner")
        self.run = ForecastRun.objects.create(data_through=date(2026, 1, 1), horizon_months=12)
        self.farmers = [Farmer.objects.create(name=f"Farmer {i}", phone=f"+91987654321{i}", sms_consent=True)
                        for i in range(3)]
        self.logs = [SMSLog.objects.create(farmer=f, run=self.run, body="msg", status="sent") for f in self.farmers]
        now = timezone.now()
        SMSLog.objects.filter(pk=self.logs[0].pk).update(sent_at=now - timedelta(days=49))
        SMSLog.objects.filter(pk=self.logs[1].pk).update(sent_at=now - timedelta(days=51))
        SMSLog.objects.filter(pk=self.logs[2].pk).update(sent_at=now - timedelta(days=400))

    def test_policy_is_50_days(self):
        self.assertEqual(settings.SMS_RETENTION_DAYS, 50)

    def test_self_service_deletion_grace_period_is_14_days(self):
        self.assertEqual(settings.ACCOUNT_DELETION_GRACE_DAYS, 14)

    def test_purge_removes_old_messages_but_keeps_recent_ones(self):
        call_command("purge_expired_data", stdout=StringIO())
        self.assertTrue(SMSLog.objects.filter(pk=self.logs[0].pk).exists())   # 49 days: kept
        self.assertFalse(SMSLog.objects.filter(pk=self.logs[1].pk).exists())  # 51 days: deleted
        self.assertFalse(SMSLog.objects.filter(pk=self.logs[2].pk).exists())  # 400 days: deleted
        self.assertEqual(Farmer.objects.count(), 3)                          # accounts are not touched

    def test_dry_run_deletes_nothing(self):
        call_command("purge_expired_data", "--dry-run", stdout=StringIO())
        self.assertEqual(SMSLog.objects.count(), 3)

    def test_purge_cleans_expired_unused_invites_and_expired_sessions(self):
        now = timezone.now()
        expired_unused = AdminInvite.objects.create(
            code_hash="a" * 64, email="old@example.com", role="data", created_by=self.owner,
            expires_at=now - timedelta(hours=1))
        active_unused = AdminInvite.objects.create(
            code_hash="b" * 64, email="new@example.com", role="data", created_by=self.owner,
            expires_at=now + timedelta(hours=1))
        used = AdminInvite.objects.create(
            code_hash="c" * 64, email="", role="data", created_by=self.owner,
            expires_at=now - timedelta(hours=1), used_at=now - timedelta(hours=2))
        old_session = Session.objects.create(session_key="oldkey", session_data="", expire_date=now - timedelta(days=1))
        live_session = Session.objects.create(session_key="livekey", session_data="", expire_date=now + timedelta(days=1))

        call_command("purge_expired_data", stdout=StringIO())
        self.assertFalse(AdminInvite.objects.filter(pk=expired_unused.pk).exists())
        self.assertTrue(AdminInvite.objects.filter(pk=active_unused.pk).exists())
        self.assertTrue(AdminInvite.objects.filter(pk=used.pk).exists())           # audit kept, no email
        self.assertFalse(Session.objects.filter(pk=old_session.pk).exists())
        self.assertTrue(Session.objects.filter(pk=live_session.pk).exists())
