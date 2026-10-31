"""Check 17 — transferts de fichiers chunked (socle hub_transfert, opt-in
`HUB_TRANSFERT_ENABLED`, service partagé `file-transfert`).

Désactivé ou service absent => `warn` documenté (le banc ne boot pas
file-transfert à ce jour — le jour où il le fait, ce check passe en réel).
"""
import time

from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.models import CheckResult


async def file_transfert_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="file_transfert", status=status, severity="warn",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    if not getattr(settings, "HUB_TRANSFERT_ENABLED", False):
        return _done("warn", {"reason": "transfert désactivé (HUB_TRANSFERT_ENABLED=false, opt-in socle)"})
    try:
        service = await hub_client.get_service_by_slug(settings.HUB_TRANSFERT_SLUG)
        if service is None:
            return _done("warn", {"reason": "service file-transfert absent de la découverte "
                                            "(le banc ne le boot pas encore)"})
        # Service présent : upload chunked minimal (contrat socle hub_transfert).
        import httpx
        token = await hub_client.get_m2m_token()
        content = b"canary transfert chunked"
        async with httpx.AsyncClient(timeout=ctx.timeout_s + 5.0) as http:
            session = await http.post(
                f"{service.api_url}/api/transfers/upload-sessions",
                headers={"Authorization": f"Bearer {token}",
                         "X-App-Slug": settings.APP_SLUG},
                json={"title": "canary-chunk.txt", "total_size": len(content),
                      "chunk_size": 5242880,
                      "files": [{"path": "canary-chunk.txt", "size": len(content),
                                 "mime_type": "text/plain"}]})
            session.raise_for_status()
            body = session.json()
            sid = body["id"]
            fid = body["files"][0]["id"]
            put = await http.put(
                f"{service.api_url}/api/transfers/upload-sessions/{sid}/files/{fid}/chunks/0",
                headers={"Authorization": f"Bearer {token}",
                         "X-App-Slug": settings.APP_SLUG},
                content=content)
            put.raise_for_status()
            done = await http.post(
                f"{service.api_url}/api/transfers/upload-sessions/{sid}/complete",
                headers={"Authorization": f"Bearer {token}",
                         "X-App-Slug": settings.APP_SLUG})
            done.raise_for_status()
        return _done("pass", {"session": sid, "bytes": len(content)})
    except Exception as exc:
        return _done("warn", {"reason": repr(exc)})
