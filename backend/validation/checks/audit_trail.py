"""Check 19 — audit Hub : les actions du canari sont tracées.

Les deux actions du cycle de vie banc : `approve_app` (approval) et
`replace_app` (re-register FORCE_REPLACE du Hub de test).
"""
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
        traces = []
        codes = {}
        for action in ("approve_app", "replace_app"):
            status_code, payload = await hub_request(
                "GET", "/api/audit/logs", ctx.admin_token,
                params={"action": action, "days": 7, "page_size": 50},
                timeout=ctx.timeout_s)
            codes[action] = status_code
            logs = (payload or {}).get("logs", []) if isinstance(payload, dict) else []
            traces += [l for l in logs if slug in str(l.get("target", ""))]
            if traces:
                return _done("pass", {"action": action, "traces": len(traces),
                                      "last_target": traces[0].get("target")})
        return _done("fail", {"error": "aucune trace d'audit pour le canari",
                              "actions": ["approve_app", "replace_app"],
                              "status_codes": codes})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
