from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from market.models import Crop, Farmer, ForecastRun, PendingBatch, Recommendation, SMSLog
from market.tests.utils import make_staff, signed_in_client


class DashboardTests(TestCase):
    def setUp(self):
        self.owner, _ = make_staff("owner@example.com", "owner")
        self.data_user, _ = make_staff("data@example.com", "data")
        self.run = ForecastRun.objects.create(data_through=date(2026, 11, 1), horizon_months=12)  # newest
        self.older_run = ForecastRun.objects.create(data_through=date(2026, 10, 1), horizon_months=12)
        # Force a clear gap so Meta.ordering (-created_at) cannot tie on fast SQLite.
        ForecastRun.objects.filter(pk=self.older_run.pk).update(created_at=timezone.now() - timedelta(days=30))
        self.crop = Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi", avg_growth_days=110,
                                        is_forecastable=True)
        Recommendation.objects.create(run=self.run, crop=self.crop, district="", rank=1, season="Rabi",
                                      sow_month=date(2026, 12, 1), harvest_month=date(2027, 3, 1),
                                      expected_price=3400, baseline_price=3000, gain_pct=13.3)
        PendingBatch.objects.create(source="manual entry", created_by=self.owner, rows=[])
        self.farmer = Farmer.objects.create(name="Ravi Kumar", phone="+919876543210", district="Salem",
                                            language="ta", sms_consent=True)
        SMSLog.objects.create(farmer=self.farmer, run=self.run, body="NilamTech test message", status="delivered")
        SMSLog.objects.create(farmer=self.farmer, run=self.older_run,
                              body="Older failed message", status="failed", error="Carrier rejected")

    def test_owner_dashboard_shows_online_operations_summary(self):
        c = signed_in_client(self.owner)
        r = c.get("/staff/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Staff dashboard")
        self.assertContains(r, "Nov 2026")
        self.assertContains(r, "Registered farmers")
        self.assertContains(r, "Message history")
        self.assertContains(r, "1 failed/undelivered")

    def test_data_admin_dashboard_hides_farmer_and_message_totals(self):
        c = signed_in_client(self.data_user)
        r = c.get("/staff/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Staff dashboard")
        self.assertContains(r, "Crop data")
        self.assertNotContains(r, "Registered farmers")
        self.assertNotContains(r, "Message history")

    def test_owner_message_history_lists_messages_with_masked_phone(self):
        c = signed_in_client(self.owner)
        r = c.get("/staff/messages/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "NilamTech test message")
        self.assertContains(r, "Carrier rejected")
        self.assertContains(r, "+91 \u2022\u2022\u2022\u2022\u2022 3210")
        self.assertContains(r, "Farmer #%d" % self.farmer.pk)
        self.assertNotContains(r, "9876543210")
        self.assertNotContains(r, "Ravi Kumar")

    def test_message_history_filters_by_status_and_district(self):
        c = signed_in_client(self.owner)
        r = c.get("/staff/messages/?status=failed")
        self.assertContains(r, "Older failed message")
        self.assertNotContains(r, "NilamTech test message")
        r = c.get("/staff/messages/?district=Salem")
        self.assertContains(r, "NilamTech test message")
        r = c.get("/staff/messages/?district=Madurai")
        self.assertNotContains(r, "NilamTech test message")
        self.assertContains(r, "No messages match these filters.")
        self.assertContains(r, "Filter")

    def test_message_history_is_owner_only(self):
        c = signed_in_client(self.data_user)
        self.assertEqual(c.get("/staff/messages/").status_code, 403)

    def test_dashboard_handles_empty_database(self):
        SMSLog.objects.all().delete()
        Farmer.objects.all().delete()
        Recommendation.objects.all().delete()
        ForecastRun.objects.all().delete()
        Crop.objects.all().delete()
        PendingBatch.objects.all().delete()
        c = signed_in_client(self.owner)
        r = c.get("/staff/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Not run yet")
        r = c.get("/staff/messages/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "No messages have been sent yet.")
