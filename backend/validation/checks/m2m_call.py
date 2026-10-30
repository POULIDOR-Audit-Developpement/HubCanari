"""Check m2m_call — appel HTTP RÉEL d'un endpoint M2M de l'app pair.

Pair absent / injoignable → `warn` (jamais fail critical : un Hub de prod
peut légitimement ne pas déployer le pair).
"""
import time

from hub_socle.hub_client import hub_client

from validation.models import CheckResult

# Endpoint M2M court et sans effet de bord chez le pair (telephonie : /api/m2m/stats)
M2M_PROBE_ENDPOINT = "/api/m2m/stats"


async def m2m_call_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="m2m_call", status=status, severity="warn",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    try:
        result = await hub_client.call_discovered_service(
            ctx.peer_slug, M2M_PROBE_ENDPOINT, method="GET", timeout=ctx.timeout_s)
        if isinstance(result, dict):
            return _done("pass", {"peer": ctx.peer_slug, "endpoint": M2M_PROBE_ENDPOINT,
                                  "response_keys": sorted(result.keys())[:8]})
        return _done("warn", {"peer": ctx.peer_slug,
                              "error": f"réponse non-JSON: {type(result).__name__}"})
    except Exception as exc:
        # Pair absent (ConnectError, 404 après re-discover, timeout…) : warn.
        return _done("warn", {"peer": ctx.peer_slug, "error": repr(exc)})
