"""Check 15 — flow OIDC COMPLET avec un client réel et un user réel :
login form (cookie `hub_oidc_session`) → authorize → code → token exchange →
userinfo (Bearer OIDC_ACCESS).
"""
import time
from urllib.parse import parse_qs, urlparse

import httpx
from hub_socle.config import get_settings

from validation.models import CheckResult


def _redirect_uri() -> str:
    settings = get_settings()
    return f"http://{settings.APP_HOST}:{settings.API_PORT}/callback"


async def oidc_full_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="oidc_full", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    hub = settings.hub_api_internal_url
    client_id = settings.APP_SLUG
    redirect_uri = _redirect_uri()

    if not settings.VALIDATION_OIDC_CLIENT_SECRET:
        return _done("fail", {"error": "VALIDATION_OIDC_CLIENT_SECRET vide — "
                                       "le banc doit créer le client OIDC AVANT le boot "
                                       "et injecter le secret"})

    try:
        async with httpx.AsyncClient(timeout=ctx.timeout_s + 5.0) as client:
            # 1. Login form → cookie hub_oidc_session (conservé par le jar)
            login = await client.post(
                f"{hub}/api/auth/token",
                data={"grant_type": "password",
                      "username": settings.VALIDATION_OIDC_USERNAME,
                      "password": settings.VALIDATION_OIDC_PASSWORD})
            if login.status_code != 200:
                return _done("fail", {"stage": "login", "status": login.status_code})
            if "hub_oidc_session" not in client.cookies:
                return _done("fail", {"stage": "login",
                                      "error": "cookie hub_oidc_session absent"})

            # 2. authorize → 302 avec code (client connu + session cookie)
            auth = await client.get(
                f"{hub}/oidc/authorize",
                params={"response_type": "code", "client_id": client_id,
                        "redirect_uri": redirect_uri, "scope": "openid profile email",
                        "state": "canary"},
                follow_redirects=False)
            if auth.status_code != 302:
                return _done("fail", {"stage": "authorize",
                                      "status": auth.status_code,
                                      "detail": auth.text[:150]})
            code = parse_qs(urlparse(auth.headers["location"]).query).get("code", [None])[0]
            if not code:
                return _done("fail", {"stage": "authorize", "error": "code absent",
                                      "location": auth.headers["location"][:150]})

            # 3. token exchange (client_secret)
            tok = await client.post(
                f"{hub}/api/oidc/token",
                data={"grant_type": "authorization_code", "code": code,
                      "redirect_uri": redirect_uri, "client_id": client_id,
                      "client_secret": settings.VALIDATION_OIDC_CLIENT_SECRET})
            if tok.status_code != 200:
                return _done("fail", {"stage": "token", "status": tok.status_code,
                                      "detail": tok.text[:200]})
            token_body = tok.json()
            for key in ("access_token", "id_token", "refresh_token"):
                if not token_body.get(key):
                    return _done("fail", {"stage": "token", "error": f"{key} absent"})

            # 4. userinfo (Bearer OIDC_ACCESS — le JWT dashboard est refusé)
            ui = await client.get(
                f"{hub}/api/oidc/userinfo",
                headers={"Authorization": f"Bearer {token_body['access_token']}"})
            if ui.status_code != 200:
                return _done("fail", {"stage": "userinfo", "status": ui.status_code,
                                      "detail": ui.text[:150]})
            userinfo = ui.json()

        return _done("pass", {"sub": userinfo.get("sub"),
                              "preferred_username": userinfo.get("preferred_username"),
                              "has_id_token": True})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
