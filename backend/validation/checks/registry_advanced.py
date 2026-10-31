"""Check 18 — registry avancé : groupe d'apps + catégorie posés sur le canari
(admin), relus depuis le registre Hub."""
import time

from hub_socle.config import get_settings
from validation.checks._hub import hub_request
from validation.models import CheckResult


async def fetch_app_id(token: str) -> int | None:
    """Id Application courant par slug (GET /api/apps/ — slash final : 307 sinon)."""
    status_code, apps = await hub_request("GET", "/api/apps/", token)
    items = apps if isinstance(apps, list) else (apps or {}).get("apps", [])
    for a in items:
        if a.get("slug") == get_settings().APP_SLUG:
            return a.get("id")
    return None


async def registry_advanced_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="registry_advanced", status=status, severity="warn",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    slug = get_settings().APP_SLUG
    try:
        app_id = await fetch_app_id(ctx.admin_token)
        if not app_id:
            return _done("fail", {"error": f"{slug} introuvable dans /api/apps/"})

        group_name = f"{slug}-group"
        status_code, group = await hub_request(
            "POST", "/api/app-groups/", ctx.admin_token,
            json_body={"name": group_name, "description": "groupe du canari (banc)"},
            timeout=ctx.timeout_s)
        group_id = (group or {}).get("id") if isinstance(group, dict) else None

        status_code, patched = await hub_request(
            "PATCH", f"/api/apps/{app_id}", ctx.admin_token,
            json_body={"group_id": group_id, "category": "validation"},
            timeout=ctx.timeout_s)

        status_code, listing = await hub_request("GET", "/api/apps/", ctx.admin_token,
                                                 timeout=ctx.timeout_s)
        items = listing if isinstance(listing, list) else (listing or {}).get("apps", [])
        ours = next((a for a in items if a.get("slug") == slug), None)
        if not ours:
            return _done("fail", {"error": "app absente après PATCH"})
        details = {"category": ours.get("category"), "group_id": ours.get("group_id"),
                   "patched": bool(patched)}
        if ours.get("category") != "validation":
            details["error"] = f"category={ours.get('category')!r} non persistée"
            return _done("fail", details)
        return _done("pass", details)
    except Exception as exc:
        return _done("warn", {"error": repr(exc)})
