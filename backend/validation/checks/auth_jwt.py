"""Check auth_jwt — crypto JWT RÉELLE.

Chaîne éprouvée : fetch JWKS (hub_client) → refresh cache (PyJWKClient, HTTP réel
vers {hub_api_internal_url}/api/auth/.well-known/jwks.json, cascade mémoire→disque)
→ vérification de la signature RSA du token APPELANT par decode_token (kid trousseau).
"""
import time

import jwt as pyjwt
from fastapi import HTTPException
from hub_socle.auth import JWKSKeyUnknownError, hub_auth
from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.models import CheckResult


def _bearer_raw(token: str) -> str:
    return token[7:].strip() if token.lower().startswith("bearer ") else token


async def auth_jwt_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="auth_jwt", status=status, severity="critical",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    try:
        jwks = await hub_client.fetch_jwks()
        if not jwks or not jwks.get("keys"):
            return _done("fail", {"error": f"JWKS vide ou inaccessible: {jwks!r}"})

        refresh = await hub_auth.refresh_jwks_cache()
        if not refresh.get("success"):
            return _done("fail", {"error": f"refresh JWKS: {refresh.get('message')}"})

        token = _bearer_raw(ctx.admin_token)
        kid = pyjwt.get_unverified_header(token).get("kid")
        payload = hub_auth.decode_token(token)
        return _done("pass", {"sub": payload.sub, "kid": kid,
                              "jwks_keys": len(jwks["keys"])})
    except JWKSKeyUnknownError as exc:
        return _done("fail", {"error": f"kid inconnu du trousseau JWKS: {exc}",
                              "kid": None})
    except pyjwt.PyJWTError as exc:
        return _done("fail", {"error": f"token invalide: {exc}"})
    except HTTPException as exc:
        return _done("fail", {"error": f"décodage refusé ({exc.status_code}): {exc.detail}"})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
