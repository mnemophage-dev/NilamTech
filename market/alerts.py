"""Best-effort failure alerts for scheduled tasks.

The webhook receives a small JSON body. `task`/`error` are the app's own fields; `text`
(Slack) and `content` (Discord) are included so common incoming webhooks work without a
relay. Alerting must never break the task response or hide its exception.
"""
import json
import urllib.request
from contextlib import contextmanager

from django.conf import settings


def post_alert(task, detail):
    url = getattr(settings, "ALERT_WEBHOOK_URL", "")
    if not url:
        return False
    detail = str(detail)[:2000]
    text = f"NilamTech scheduled task failed: {task}: {detail}"
    body = json.dumps({"task": task, "error": detail, "text": text, "content": text}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:  # noqa: BLE001 - alerting must never break the task
        return False
    return True


@contextmanager
def alert_on_failure(task):
    """Report an unhandled exception from a management command, then re-raise it."""
    try:
        yield
    except Exception as exc:
        detail = str(exc) or type(exc).__name__
        post_alert(task, f"{type(exc).__name__}: {detail}")
        raise
