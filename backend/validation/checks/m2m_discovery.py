"""Check m2m_discovery — le canari voit ses voisins via /api/apps/discover."""
import time

from hub_socle.hub_client import hub_client

from validation.models import CheckResult


async def m2m_discovery_check(ctx) -> CheckResult:
    start = time.monotonic()
    try:
        services = await hub_client.discover_services(force_refresh=True)
        peers = sorted(services.keys())
        status = "pass" if services else "fail"
        return CheckResult(check="m2m_discovery", status=status, severity="critical",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details={"peers": peers, "count": len(peers)})
    except Exception as exc:
        return CheckResult(check="m2m_discovery", status="fail", severity="critical",
                           mode="safe", duration_ms=int((time.monotonic() - start) * 1000),
                           details={"error": repr(exc)})
