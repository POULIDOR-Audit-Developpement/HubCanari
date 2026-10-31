"""Check 19 — audit Hub : les actions du canari (approve_app) sont tracées."""
import time

from hub_socle.config import get_settings
from validation.checks._hub import hub_request
from validation.models import CheckResult


async def audit_trail_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="audit_trail", status=status, severity="warn",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    slug = get_settings().APP_SLUG
    try:
        status_code, payload = await hub_request(
            "GET", "/api/audit/logs", ctx.admin_token,
            params={"action": "approve_app", "days": 7, "page_size": 50},
            timeout=ctx.timeout_s)
        logs = (payload or {}).get("logs", [])
        ours = [l for l in logs if slug in str(l.get("target", ""))]
        if not ours:
            return _done("fail", {"error": "aucune trace approve_app pour le canari",
                                  "logs_seen": len(logs)})
        return _done("pass", {"traces": len(ours),
                              "last_target": ours[0].get("target")})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
