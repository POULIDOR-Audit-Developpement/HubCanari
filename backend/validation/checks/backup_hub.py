"""Check 13 — sauvegarde STOCKÉE SUR LE HUB : sync-to-hub → liste Hub →
sync-from-hub. Complète le round-trip local (backup_restore) en prouvant la
chaîne Hub (POST /api/apps/{slug}/backup + latest + restore rappelé par le Hub).
"""
import time

import httpx
from hub_socle.config import get_settings

from validation.checks._hub import hub_request
from validation.models import CheckResult


async def _self_request(app, token: str, method: str, path: str,
                        json_body: dict = None) -> tuple[int, dict]:
    """Appel à l'app elle-même (routes /api/admin/sync-*) avec le jeton admin."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.request(method, path, json=json_body,
                                    headers={"Authorization": token})
        try:
            return resp.status_code, resp.json()
        except Exception:
            return resp.status_code, {"raw": resp.text[:200]}


async def backup_hub_check(ctx) -> CheckResult:
    from main import app  # self-sondage des routes sync-*
    from hub_socle.hub_client import hub_client

    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="backup_hub", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    slug = get_settings().APP_SLUG
    try:
        # 1. sync-to-hub (l'app pousse son backup sur le Hub)
        status, body = await _self_request(app, ctx.admin_token, "POST",
                                           "/api/admin/sync-to-hub",
                                           {"description": "[canary] validation",
                                            "tags": ["canary"]})
        if status != 200 or not body.get("success"):
            return _done("fail", {"stage": "sync-to-hub", "status_code": status,
                                  "detail": str(body)[:200]})
        backup_id = body.get("backup_id")

        # 2. le backup est listé côté Hub
        status_code, listing = await hub_request(
            "GET", f"/api/apps/{slug}/backup", ctx.admin_token,
            timeout=ctx.timeout_s)
        backups = (listing or {}).get("backups", []) if isinstance(listing, dict) else []
        found = any(b.get("backup_id") == backup_id for b in backups)
        if not found:
            return _done("fail", {"stage": "hub-list", "backup_id": backup_id,
                                  "hub_total": len(backups)})

        # 3. sync-from-hub : le Hub rappelle POST /api/admin/restore sur l'app
        status, body = await _self_request(app, ctx.admin_token, "POST",
                                           "/api/admin/sync-from-hub",
                                           {"backup_id": backup_id,
                                            "clear_existing": False})
        errors = body.get("errors") or []
        if status != 200 or not body.get("success") or errors:
            return _done("fail", {"stage": "sync-from-hub", "status_code": status,
                                  "errors": errors or str(body)[:200]})
        return _done("pass", {"backup_id": backup_id,
                              "hub_backups": len(backups),
                              "imported": body.get("total_imported")})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})


# Override budget runner : la chaîne Hub (push→list→restore rappelé) est lente.
backup_hub_check.check_timeout = 90.0
