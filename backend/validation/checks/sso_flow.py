"""Check sso_flow — discovery OIDC (safe, prod) + redirect authorize (full, banc)."""
import time

import httpx
from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.models import CheckResult


async def sso_flow_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="sso_flow", status=status, severity="critical",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    try:
        discovery = await hub_client.call_hub_endpoint(
            "/.well-known/openid-configuration", timeout=ctx.timeout_s)
        if not discovery or "issuer" not in discovery:
            return _done("fail", {"error": f"discovery OIDC invalide: {discovery!r}"})
        details = {"issuer": discovery.get("issuer")}

        if ctx.profile == "full":
            # Flow réel côté serveur : authorize doit répondre 302 (redirect login/code).
            async with httpx.AsyncClient(timeout=ctx.timeout_s) as client:
                resp = await client.get(f"{settings.hub_api_internal_url}/api/auth/authorize",
                                        params={"response_type": "code",
                                                "client_id": settings.APP_SLUG},
                                        follow_redirects=False)
            redirected = resp.status_code in (301, 302, 303, 307) and bool(resp.headers.get("location"))
            details["authorize_redirect"] = redirected
            details["authorize_status"] = resp.status_code
            if not redirected:
                return _done("fail", details)
        return _done("pass", details)
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
