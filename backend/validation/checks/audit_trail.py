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

    settings = get_settings()
    slug = settings.APP_SLUG
    name = (settings.APP_NAME or "").lower()
    try:
        # Toute action d'audit ciblant l'app (slug OU nom) prouve le trail —
        # sans filtre d'action : sur prod, l'approbation/registration peuvent
        # être tracées sous des actions différentes du banc.
        status_code, payload = await hub_request(
            "GET", "/api/audit/logs", ctx.admin_token,
            params={"days": 7, "page_size": 200},
            timeout=ctx.timeout_s)
        codes = {"unfiltered": status_code}
        logs = (payload or {}).get("logs", []) if isinstance(payload, dict) else []
        traces = [l for l in logs
                  if slug in str(l.get("target", ""))
                  or (name and name in str(l.get("target", "")).lower())
                  or slug in str(l.get("details", ""))]
        actions_seen = sorted({l.get("action") for l in traces})
        if traces:
            return _done("pass", {"traces": len(traces),
                                  "actions_seen": actions_seen[:6],
                                  "last_target": traces[0].get("target")})
        return _done("fail", {"error": "aucune trace d'audit ciblant le canari",
                              "status_codes": codes,
                              "logs_scanned": len(logs)})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
