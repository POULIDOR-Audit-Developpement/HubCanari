"""Check 16 — santé de l'app VUE PAR LE HUB : GET /api/apps/health (le Hub
sonde chaque app en HTTP) → le canari doit apparaître `online`."""
import time

from hub_socle.config import get_settings
from validation.checks._hub import hub_request
from validation.models import CheckResult


async def hub_health_view_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="hub_health_view", status=status,
                           severity="critical", mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    slug = get_settings().APP_SLUG
    try:
        status_code, payload = await hub_request(
            "GET", "/api/apps/health", ctx.admin_token,
            timeout=max(ctx.timeout_s, 20.0))
        apps = (payload or {}).get("apps", []) if isinstance(payload, dict) else []
        ours = next((a for a in apps if a.get("slug") == slug), None)
        if ours is None:
            return _done("fail", {"error": "app absente de /api/apps/health",
                                  "known": [a.get("slug") for a in apps]})
        status_value = ours.get("status")
        details = {"status": status_value, "latency_ms": ours.get("latency_ms"),
                   "version": ours.get("version")}
        if status_value == "online":
            return _done("pass", details)
        return _done("fail", details)
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
