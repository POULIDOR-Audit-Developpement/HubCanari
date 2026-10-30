"""Check registration — statut d'enregistrement au Hub via /api/health (hub_connected)."""
import time

from validation.models import CheckResult


async def registration_check(ctx) -> CheckResult:
    """hub_connected (= app.state.is_registered côté socle) doit être vrai."""
    start = time.monotonic()
    try:
        resp = await ctx.http.get("/api/health")
        health = resp.json()
        hub_connected = bool(health.get("hub_connected"))
        status = "pass" if hub_connected else "fail"
        return CheckResult(
            check="registration", status=status, severity="critical", mode="safe",
            duration_ms=int((time.monotonic() - start) * 1000),
            details={"hub_connected": hub_connected,
                     "app_slug": health.get("app")},
        )
    except Exception as exc:
        return CheckResult(check="registration", status="fail", severity="critical",
                           mode="safe", duration_ms=int((time.monotonic() - start) * 1000),
                           details={"error": repr(exc)})
