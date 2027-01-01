import json
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from market.alerts import post_alert


@override_settings(ALERT_WEBHOOK_URL="https://alerts.example/hook")
class PostAlertTests(TestCase):
    @mock.patch("market.alerts.urllib.request.urlopen")
    def test_alert_payload_has_app_and_chat_webhook_fields(self, urlopen):
        self.assertTrue(post_alert("monthly", "run_forecasts: boom"))
        req = urlopen.call_args.args[0]
        body = json.loads(req.data.decode())
        self.assertEqual(body["task"], "monthly")
        self.assertEqual(body["error"], "run_forecasts: boom")
        self.assertIn("monthly", body["text"])
        self.assertEqual(body["text"], body["content"])
        self.assertEqual(req.get_header("Content-type"), "application/json")

    @mock.patch("market.alerts.urllib.request.urlopen", side_effect=OSError("down"))
    def test_alert_failure_is_swallowed(self, _urlopen):
        self.assertFalse(post_alert("purge", "boom"))

    @override_settings(ALERT_WEBHOOK_URL="")
    @mock.patch("market.alerts.urllib.request.urlopen")
    def test_no_webhook_configured(self, urlopen):
        self.assertFalse(post_alert("purge", "boom"))
        urlopen.assert_not_called()


@override_settings(ALERT_WEBHOOK_URL="https://alerts.example/hook")
class ManagementCommandAlertTests(TestCase):
    @mock.patch("market.alerts.post_alert")
    @mock.patch("market.management.commands.purge_expired_data.timezone.now",
                side_effect=RuntimeError("db down"))
    def test_purge_command_failure_triggers_alert(self, _now, post_alert):
        with self.assertRaises(RuntimeError):
            call_command("purge_expired_data", stdout=StringIO())
        post_alert.assert_called_once()
        self.assertEqual(post_alert.call_args.args[0], "purge")
        self.assertIn("db down", post_alert.call_args.args[1])

    @mock.patch("market.alerts.post_alert")
    def test_run_forecasts_command_error_triggers_alert(self, post_alert):
        with self.assertRaises(CommandError):
            call_command("run_forecasts", stdout=StringIO())
        post_alert.assert_called_once()
        self.assertEqual(post_alert.call_args.args[0], "run_forecasts")
        self.assertIn("No district market data", post_alert.call_args.args[1])

    @mock.patch("market.alerts.post_alert")
    def test_send_alerts_without_forecast_run_triggers_alert(self, post_alert):
        with self.assertRaises(CommandError):
            call_command("send_alerts", stdout=StringIO())
        post_alert.assert_called_once()
        self.assertEqual(post_alert.call_args.args[0], "send_alerts")
        self.assertIn("No forecast run", post_alert.call_args.args[1])
