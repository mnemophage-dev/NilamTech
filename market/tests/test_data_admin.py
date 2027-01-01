from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from market.models import Crop, CropSeason, ForecastRun, MarketRecord, PendingBatch
from market.tests.utils import make_staff, signed_in_client

CROP = "Ragi(Finger Millet)"


def completed_month():
    return (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def agmarknet_csv(*data_rows):
    header = ("State/UT,District,Commodity Group,Commodity,Month,MSP,Arrival Quantity 2025-2026,"
              "Arrival Unit,Min Price 2025-2026,Modal Price 2025-2026,Max Price 2025-2026,Price Unit")
    return "\n".join(["All Type of Report (All Grades)", header, *data_rows]) + "\n"


VALID_ROWS = [
    "Tamil Nadu,Salem,Cereals,Ragi(Finger Millet),January-2025,3000,120.5,Metric Tonnes,3100,3350,3500,Rs./Quintal",
    "Tamil Nadu,Salem,Cereals,Maize,February-2025,2500,80,Metric Tonnes,2000,2150,2300,Rs./Quintal",
    "Tamil Nadu,Salem,Cereals,Ragi(Finger Millet),April-2025,3000,70,Metric Tonnes,3100,3350,3500,Rs./Quintal",
]


class DataAccessTests(TestCase):
    def test_anonymous_is_sent_to_staff_login(self):
        self.assertRedirects(Client().get("/staff/data/"), "/staff/login/", fetch_redirect_response=False)

    def test_data_admin_and_owner_can_open_crop_data_page(self):
        for email, role in [("data@example.com", "data"), ("owner@example.com", "owner")]:
            user, _ = make_staff(email, role)
            c = signed_in_client(user)
            r = c.get("/staff/data/")
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Crop data")
            self.assertContains(r, "Run forecasts now")

    def test_anonymous_cannot_trigger_forecasts(self):
        r = Client().post("/staff/data/run-forecasts/")
        self.assertRedirects(r, "/staff/login/", fetch_redirect_response=False)


class RunForecastsButtonTests(TestCase):
    def setUp(self):
        self.user, _ = make_staff("data@example.com", "data")
        self.client = signed_in_client(self.user)

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get("/staff/data/run-forecasts/").status_code, 405)

    @mock.patch("market.staff.call_command")
    def test_button_runs_the_forecast_command_and_reports_success(self, call_command):
        run = ForecastRun.objects.create(data_through=date(2026, 12, 1), horizon_months=12)
        r = self.client.post("/staff/data/run-forecasts/")
        self.assertRedirects(r, "/staff/data/?forecast=1", fetch_redirect_response=False)
        call_command.assert_called_once()
        self.assertEqual(call_command.call_args.args[0], "run_forecasts")
        self.assertEqual(call_command.call_args.kwargs["workers"], 1)
        r = self.client.get("/staff/data/?forecast=1")
        self.assertContains(r, "Forecasts refreshed.")
        self.assertContains(r, f"{run.data_through:%b %Y}")

    @mock.patch("market.staff.call_command", side_effect=RuntimeError("not enough data"))
    def test_failure_is_shown_on_the_data_page(self, _call):
        r = self.client.post("/staff/data/run-forecasts/", follow=True)
        self.assertContains(r, "Forecast run failed: not enough data")


class ManualEntryTests(TestCase):
    def setUp(self):
        self.user, _ = make_staff("data@example.com", "data")
        self.client = signed_in_client(self.user)

    def _post(self, **overrides):
        data = {"manual": "1", "crop": CROP, "district": "Salem", "month": completed_month(),
                "qty": "125.5", "price": "3350.25"}
        data.update(overrides)
        return self.client.post("/staff/data/", data)

    def test_manual_row_is_staged_reviewed_and_approved(self):
        r = self._post()
        batch = PendingBatch.objects.get()
        self.assertRedirects(r, f"/staff/data/{batch.pk}/", fetch_redirect_response=False)
        self.assertEqual(batch.status, "pending")
        self.assertEqual(batch.created_by, self.user)
        self.assertEqual(batch.rows, [[CROP, "Salem", completed_month() + "-01", 125.5, 3350.25]])

        r = self.client.get(f"/staff/data/{batch.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["overwrites"], 0)
        self.assertContains(r, CROP)

        r = self.client.post(f"/staff/data/{batch.pk}/", {"decision": "approve"})
        self.assertRedirects(r, f"/staff/data/?approved={batch.pk}", fetch_redirect_response=False)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "approved")
        self.assertEqual(batch.reviewed_by, self.user)
        self.assertIsNotNone(batch.reviewed_at)
        record = MarketRecord.objects.get()
        self.assertEqual(record.crop.name, CROP)
        self.assertEqual((record.district, record.month), ("Salem", date.fromisoformat(completed_month() + "-01")))
        self.assertEqual(record.arrival_qty_mt, Decimal("125.50"))
        self.assertEqual(record.modal_price, Decimal("3350.25"))
        self.assertTrue(CropSeason.objects.filter(crop__name=CROP).exists())
        self.assertEqual(Crop.objects.get(name=CROP).avg_growth_days, 110)

    def test_reject_leaves_crop_database_untouched_and_records_reviewer(self):
        batch = PendingBatch.objects.create(source="manual entry", created_by=self.user, rows=[[CROP, "Salem", "2025-01-01", 10, 3000]])
        r = self.client.post(f"/staff/data/{batch.pk}/", {"decision": "reject"})
        self.assertRedirects(r, f"/staff/data/?rejected={batch.pk}", fetch_redirect_response=False)
        batch.refresh_from_db()
        self.assertEqual((batch.status, batch.reviewed_by), ("rejected", self.user))
        self.assertIsNotNone(batch.reviewed_at)
        self.assertFalse(MarketRecord.objects.exists())

    def test_approval_counts_overwrites_and_replaces_the_value(self):
        crop = Crop.objects.create(name=CROP, display_name="Ragi", avg_growth_days=110)
        MarketRecord.objects.create(crop=crop, district="Salem", month=date.fromisoformat(completed_month() + "-01"),
                                    arrival_qty_mt=Decimal("10"), modal_price=Decimal("1000"))
        self._post(price="3999")
        batch = PendingBatch.objects.get()
        r = self.client.get(f"/staff/data/{batch.pk}/")
        self.assertEqual(r.context["overwrites"], 1)
        self.assertContains(r, "would overwrite an existing")
        self.client.post(f"/staff/data/{batch.pk}/", {"decision": "approve"})
        record = MarketRecord.objects.get()
        self.assertEqual(record.modal_price, Decimal("3999.00"))
        self.assertEqual(MarketRecord.objects.count(), 1)

    def test_second_decision_on_an_already_reviewed_batch_changes_nothing(self):
        self._post()
        batch = PendingBatch.objects.get()
        self.client.post(f"/staff/data/{batch.pk}/", {"decision": "reject"})
        r = self.client.post(f"/staff/data/{batch.pk}/", {"decision": "approve"})
        self.assertRedirects(r, "/staff/data/", fetch_redirect_response=False)
        batch.refresh_from_db()
        self.assertEqual(batch.status, "rejected")
        self.assertFalse(MarketRecord.objects.exists())

    def test_bad_manual_values_are_explained_and_nothing_is_staged(self):
        cases = [
            ({"month": date.today().strftime("%Y-%m")}, "Only completed months"),
            ({"month": "not-a-month"}, "Choose the month"),
            ({"qty": "0"}, "Arrivals must be more than 0"),
            ({"price": "-5"}, "Modal price must be more than 0"),
            ({"qty": "abc"}, "must be numbers"),
            ({"crop": "Not A Crop"}, "Choose a crop"),
            ({"district": "Atlantis"}, "Choose a Tamil Nadu district"),
        ]
        for overrides, expected in cases:
            with self.subTest(overrides=overrides):
                r = self._post(**overrides)
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, expected)
                self.assertFalse(PendingBatch.objects.exists())


class CsvUploadTests(TestCase):
    def setUp(self):
        self.user, _ = make_staff("data@example.com", "data")
        self.client = signed_in_client(self.user)

    def _upload(self, text, name="agmarknet_test.csv"):
        f = SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/csv")
        return self.client.post("/staff/data/", {"file": f})

    def test_upload_flows_through_clean_data_and_waits_for_approval(self):
        rows = [
            *VALID_ROWS,
            # dropped: outside Tamil Nadu
            "Karnataka,Bengaluru,Cereals,Ragi(Finger Millet),January-2025,3000,50,Metric Tonnes,3000,3200,3400,Rs./Quintal",
            # dropped: commodity has no growth-days entry
            "Tamil Nadu,Salem,Pulses,Green Peas,March-2025,100,10,Metric Tonnes,100,120,140,Rs./Quintal",
            # dropped: zero arrivals
            "Tamil Nadu,Salem,Cereals,Ragi(Finger Millet),March-2025,3000,0,Metric Tonnes,3100,3350,3500,Rs./Quintal",
        ]
        r = self._upload(agmarknet_csv(*rows))
        batch = PendingBatch.objects.get()
        self.assertRedirects(r, f"/staff/data/{batch.pk}/", fetch_redirect_response=False)
        self.assertEqual(len(batch.rows), 3)
        self.assertEqual(batch.source, "agmarknet_test.csv")
        self.assertEqual(batch.dropped.get("not Tamil Nadu"), 1)
        self.assertEqual(batch.dropped.get("commodity not in growth_data.py"), 1)
        self.assertEqual(batch.dropped.get("missing or zero price/arrivals"), 1)
        # Nothing is in the live tables before approval.
        self.assertFalse(MarketRecord.objects.exists())
        self.assertFalse(Crop.objects.exists())

        r = self.client.get(f"/staff/data/{batch.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Rows removed by the cleaner")
        self.assertContains(r, "not Tamil Nadu")
        self.assertContains(r, "Preview: first 3 rows of 3")

        r = self.client.post(f"/staff/data/{batch.pk}/", {"decision": "approve"})
        self.assertRedirects(r, f"/staff/data/?approved={batch.pk}", fetch_redirect_response=False)
        self.assertEqual(MarketRecord.objects.count(), 3)
        self.assertEqual(set(Crop.objects.values_list("name", flat=True)), {CROP, "Maize"})
        ragi_jan = MarketRecord.objects.get(crop__name=CROP, month=date(2025, 1, 1))
        self.assertEqual((ragi_jan.district, ragi_jan.modal_price), ("Salem", Decimal("3350.00")))
        batch.refresh_from_db()
        self.assertEqual((batch.status, batch.reviewed_by), ("approved", self.user))
        self.assertIsNotNone(batch.reviewed_at)

    def test_any_signed_in_admin_can_approve_a_batch_another_admin_uploaded(self):
        self._upload(agmarknet_csv(*VALID_ROWS))
        batch = PendingBatch.objects.get()
        owner, _ = make_staff("owner@example.com", "owner")
        owner_client = signed_in_client(owner)
        r = owner_client.post(f"/staff/data/{batch.pk}/", {"decision": "approve"})
        self.assertRedirects(r, f"/staff/data/?approved={batch.pk}", fetch_redirect_response=False)
        batch.refresh_from_db()
        self.assertEqual((batch.status, batch.reviewed_by), ("approved", owner))

    def test_wrong_layout_is_reported_clearly(self):
        f = SimpleUploadedFile("bad.csv", b"hello,world\n1,2\n", content_type="text/csv")
        r = self.client.post("/staff/data/", {"file": f})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Could not process")
        self.assertContains(r, "unexpected layout")
        self.assertFalse(PendingBatch.objects.exists())

    def test_only_csv_files_up_to_4_mb_are_accepted(self):
        r = self._upload("hello", name="notes.txt")
        self.assertContains(r, "Upload a .csv file")
        big = SimpleUploadedFile("big.csv", b"x" * 4_000_001, content_type="text/csv")
        r = self.client.post("/staff/data/", {"file": big})
        self.assertContains(r, "over 4 MB")
        self.assertFalse(PendingBatch.objects.exists())

    def test_recent_decisions_are_listed(self):
        batch = PendingBatch.objects.create(source="manual entry", created_by=self.user, rows=[[CROP, "Salem", "2025-01-01", 10, 3000]])
        self.client.post(f"/staff/data/{batch.pk}/", {"decision": "reject"})
        r = self.client.get("/staff/data/")
        self.assertContains(r, "Recent decisions")
        self.assertContains(r, "Rejected")
        self.assertContains(r, self.user.username)
