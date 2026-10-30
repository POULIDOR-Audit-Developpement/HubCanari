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
            # Flow OIDC réel : le banc crée le client OIDC de l'app avant le run.
            # « Monté » se lit dans l'OpenAPI (un client inconnu répond 404
            # MÉTIER — indistinguable d'un 404 de routage par le seul statut).
            async with httpx.AsyncClient(timeout=ctx.timeout_s) as client:
                spec = await client.get(f"{settings.hub_api_internal_url}/openapi.json")
                mounted = spec.status_code == 200 and "/oidc/authorize" in spec.text
                resp = await client.get(f"{settings.hub_api_internal_url}/oidc/authorize",
                                        params={"response_type": "code",
                                                "client_id": settings.APP_SLUG,
                                                "redirect_uri": f"{settings.hub_api_internal_url}/callback"},
                                        follow_redirects=False)
            details["authorize_status"] = resp.status_code
            details["authorize_redirect"] = resp.status_code in (301, 302, 303, 307)
            if not mounted:
                details["error"] = "flow OIDC non monté (absent de l'OpenAPI du Hub)"
                return _done("fail", details)
            if resp.status_code >= 500:
                details["error"] = "authorize en erreur serveur"
                return _done("fail", details)
        return _done("pass", details)
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
