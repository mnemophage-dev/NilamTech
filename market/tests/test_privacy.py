from datetime import date, timedelta
from io import StringIO

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from market.models import AdminInvite, DeletionRecord, Farmer, ForecastRun, SMSLog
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
