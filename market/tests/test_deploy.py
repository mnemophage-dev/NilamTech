import os
from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from nilamtech.settings import _database_config
from market.models import Farmer, ForecastRun, SMSLog


class DatabaseConfigTests(TestCase):
    def test_database_url_is_parsed_and_remote_hosts_require_ssl(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://nilamtech:p%40ss@ep-demo.neon.tech/neondb"}, clear=True):
            cfg = _database_config()
        self.assertEqual(cfg["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(cfg["NAME"], "neondb")
        self.assertEqual(cfg["USER"], "nilamtech")
        self.assertEqual(cfg["PASSWORD"], "p@ss")
        self.assertEqual(cfg["HOST"], "ep-demo.neon.tech")
        self.assertEqual(cfg["PORT"], "5432")
        self.assertEqual(cfg["OPTIONS"], {"sslmode": "require"})

    def test_database_url_sslmode_from_query_is_respected(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@localhost/db?sslmode=disable"}, clear=True):
            cfg = _database_config()
        self.assertEqual(cfg["OPTIONS"], {"sslmode": "disable"})

    def test_local_postgres_variables_need_no_ssl_by_default(self):
        with patch.dict(os.environ, {"POSTGRES_DB": "nilamtech", "POSTGRES_PASSWORD": "pw"}, clear=True):
            cfg = _database_config()
        self.assertEqual((cfg["NAME"], cfg["HOST"], cfg["PORT"]), ("nilamtech", "localhost", "5432"))
        self.assertNotIn("OPTIONS", cfg)

    def test_remote_postgres_variables_default_to_require_ssl(self):
        env = {"POSTGRES_HOST": "db.example.com", "POSTGRES_PASSWORD": "pw"}
        with patch.dict(os.environ, env, clear=True):
            cfg = _database_config()
        self.assertEqual(cfg["OPTIONS"], {"sslmode": "require"})


@override_settings(CRON_SECRET="test-cron-secret")
class PurgeCronEndpointTests(TestCase):
    def setUp(self):
        farmer = Farmer.objects.create(name="Ravi", phone="+919876543210", sms_consent=True)
        other = Farmer.objects.create(name="Meena", phone="+919876543211", sms_consent=True)
        run = ForecastRun.objects.create(data_through=date(2026, 1, 1), horizon_months=12)
        old = SMSLog.objects.create(farmer=farmer, run=run, body="old", status="sent")
        fresh = SMSLog.objects.create(farmer=other, run=run, body="fresh", status="sent")
        SMSLog.objects.filter(pk=old.pk).update(sent_at=timezone.now() - timedelta(days=51))
        SMSLog.objects.filter(pk=fresh.pk).update(sent_at=timezone.now() - timedelta(days=2))
        self.old, self.fresh = old, fresh

    def test_get_is_not_allowed_and_missing_or_wrong_secret_is_rejected(self):
        self.assertEqual(self.client.get("/tasks/purge-expired-data/").status_code, 405)
        self.assertEqual(self.client.post("/tasks/purge-expired-data/").status_code, 403)
        r = self.client.post("/tasks/purge-expired-data/", HTTP_AUTHORIZATION="Bearer wrong")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(SMSLog.objects.count(), 2)

    def test_post_with_bearer_secret_runs_purge(self):
        r = self.client.post("/tasks/purge-expired-data/", HTTP_AUTHORIZATION="Bearer test-cron-secret")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertTrue(any("SMS/message logs" in line for line in data["output"]))
        self.assertFalse(SMSLog.objects.filter(pk=self.old.pk).exists())
        self.assertTrue(SMSLog.objects.filter(pk=self.fresh.pk).exists())

    @override_settings(CRON_SECRET="")
    def test_endpoint_is_hidden_when_no_secret_is_configured(self):
        r = self.client.post("/tasks/purge-expired-data/", HTTP_AUTHORIZATION="Bearer anything")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(SMSLog.objects.count(), 2)
