"""Check 20 — profils utilisateurs : un profil (rôle viewer sur le canari)
appliqué à l'utilisateur de test, visible dans GET /api/auth/me de ce user."""
import time

import httpx
from hub_socle.config import get_settings
from validation.checks._hub import hub_request
from validation.models import CheckResult


async def _get_with_token(url: str, token: str) -> dict:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
        return resp.json()


async def _login_user(hub_url: str, username: str, password: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{hub_url}/api/auth/token",
            data={"grant_type": "password", "username": username,
                  "password": password})
        return (resp.json() or {}).get("access_token")


async def user_profiles_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="user_profiles", status=status, severity="warn",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    slug = settings.APP_SLUG
    hub_url = settings.hub_api_internal_url
    try:
        status_code, apps = await hub_request("GET", "/api/apps/", ctx.admin_token,
                                              timeout=ctx.timeout_s)
        items = apps if isinstance(apps, list) else (apps or {}).get("apps", [])
        ours = next((a for a in items if a.get("slug") == slug), None)
        if not ours:
            return _done("fail", {"error": "app introuvable côté Hub"})
        app_pk = ours["id"]

        status_code, users = await hub_request("GET", "/api/users/", ctx.admin_token,
                                               timeout=ctx.timeout_s)
        items_u = users if isinstance(users, list) else (users or {}).get("users", [])
        test_user = next((u for u in items_u
                          if u.get("username") == settings.NOTIF_TEST_USER), None)
        if not test_user:
            return _done("fail", {"error": f"{settings.NOTIF_TEST_USER} introuvable"})

        status_code, profile = await hub_request(
            "POST", "/api/profiles/", ctx.admin_token,
            json_body={"name": f"{slug}-viewer-{time.strftime('%H%M%S')}",
                       "app_roles": [{"app_id": app_pk, "role": "viewer"}]},
            timeout=ctx.timeout_s)
        profile_id = (profile or {}).get("id")
        if not profile_id:
            return _done("fail", {"stage": "create", "resp": str(profile)[:200]})

        status_code, applied = await hub_request(
            "POST", f"/api/profiles/{profile_id}/apply", ctx.admin_token,
            json_body={"user_ids": [test_user["id"]], "sync_roles": True},
            timeout=ctx.timeout_s)
        if not (applied or {}).get("updated_count"):
            return _done("fail", {"stage": "apply", "resp": str(applied)[:200]})

        # Rôle issu du profil visible côté user (login + /me, token FRAIS)
        user_token = await _login_user(hub_url, settings.NOTIF_TEST_USER,
                                       settings.VALIDATION_TEST_USER_PASSWORD)
        if not user_token:
            return _done("fail", {"stage": "login-test-user"})
        me = await _get_with_token(f"{hub_url}/api/auth/me", user_token)
        apps_seen = {a.get("slug"): a.get("role") for a in me.get("applications", [])}
        role_seen = apps_seen.get(slug)
        if role_seen != "viewer":
            return _done("fail", {"stage": "me", "role_seen": role_seen,
                                  "apps_seen": list(apps_seen)})
        return _done("pass", {"profile_id": profile_id, "role_seen": role_seen})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
