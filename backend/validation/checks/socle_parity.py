"""Check socle_parity — alignement version socle : image (paquet importé) ==
.env (APP_SOCLE_VERSION) == health (socle_version). La 4ᵉ vérification
(hub exec dans l'image Docker) est faite côté banc.
"""
import time

from hub_socle import __version__ as socle_version_imported
from hub_socle.config import get_settings

from validation.models import CheckResult


async def socle_parity_check(ctx) -> CheckResult:
    start = time.monotonic()
    try:
        resp = await ctx.http.get("/api/health")
        health = resp.json()
        v_health = health.get("socle_version")
        v_env = get_settings().APP_SOCLE_VERSION
        details = {"image": socle_version_imported, "env": v_env, "health": v_health}
        aligned = socle_version_imported == v_env == v_health
        return CheckResult(check="socle_parity",
                           status="pass" if aligned else "fail",
                           severity="critical", mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)
    except Exception as exc:
        return CheckResult(check="socle_parity", status="fail", severity="critical",
                           mode="safe", duration_ms=int((time.monotonic() - start) * 1000),
                           details={"error": repr(exc)})
