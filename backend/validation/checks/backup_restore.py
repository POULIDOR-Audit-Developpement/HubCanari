"""Check backup_restore — round-trip réel : create → download → restore (upsert),
via les endpoints /api/admin/* de l'app elle-même (ctx.http + jeton admin).
"""
import time

from validation.models import CheckResult


async def backup_restore_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="backup_restore", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    headers = {"Authorization": ctx.admin_token}
    try:
        # 1. create
        resp = await ctx.http.post("/api/admin/backup", headers=headers)
        if resp.status_code != 200:
            return _done("fail", {"stage": "create", "status_code": resp.status_code,
                                  "detail": resp.text[:300]})
        meta = resp.json()
        backup_id = meta.get("backup_id") or (meta.get("metadata") or {}).get("backup_id")

        # 2. download
        download = await ctx.http.get("/api/admin/backup/download",
                                      params={"backup_id": backup_id}, headers=headers)
        if download.status_code != 200:
            return _done("fail", {"stage": "download", "status_code": download.status_code,
                                  "backup_id": backup_id})
        content = getattr(ctx, "corrupt_payload", None) or download.content

        # 3. restore (upsert, sans purge)
        restore = await ctx.http.post(
            "/api/admin/restore", headers=headers,
            files={"file": ("backup.zip", content, "application/zip")},
            data={"clear_existing": "false"})
        if restore.status_code != 200:
            return _done("fail", {"stage": "restore", "status_code": restore.status_code,
                                  "detail": restore.text[:300]})
        body = restore.json()
        stats = body.get("stats", body)
        raw_errors = stats.get("errors", 0)
        errors = len(raw_errors) if isinstance(raw_errors, list) else int(raw_errors or 0)
        details = {"backup_id": backup_id, "errors": errors,
                   "imported": stats.get("imported"), "updated": stats.get("updated"),
                   "bytes": len(content)}
        if errors:
            details["errors_detail"] = (stats.get("errors_detail")
                                        or raw_errors if isinstance(raw_errors, list) else None)
            return _done("fail", details)
        return _done("pass", details)
    except Exception as exc:
        return _done("fail", {"stage": "exception", "error": repr(exc)})
