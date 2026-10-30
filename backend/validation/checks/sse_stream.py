"""Check sse_stream — consommation RÉELLE du flux Hub (/api/events/stream) :
joignable, content-type event-stream, premier événement reçu, reconnexion OK.
Sous asyncio.wait_for : flux muet => fail timeout (jamais de hang).
"""
import asyncio
import time

import httpx
from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.models import CheckResult

# Plancher de lecture : le ping Hub arrive ~15 s par connexion. Constante
# module pour être monkeypatchée dans les tests (sinon le test « flux muet »
# coûte 20 s — I3 review).
SSE_READ_FLOOR_S = 20.0


async def _read_first_event(client: httpx.AsyncClient, url: str, headers: dict) -> str:
    """Ouvre le flux et retourne le premier chunk SSE (data: OU event:)."""
    async with client.stream("GET", url, headers=headers) as resp:
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} sur le flux SSE")
        content_type = resp.headers.get("content-type", "")
        if "text/event-stream" not in content_type:
            raise RuntimeError(f"content-type inattendu: {content_type!r}")
        async for chunk in resp.aiter_text():
            # Le Hub pousse d'abord `data: {"type": "connected"}` (sans ligne
            # event:) puis des `event: ping` — un chunk SSE suffit à prouver
            # la consommation réelle du flux.
            if "data:" in chunk or "event:" in chunk:
                return chunk


async def sse_stream_check(ctx) -> CheckResult:
    """⏱ check_timeout = 45 s : le ping Hub arrive ~15 s par connexion,
    x2 (consommation + reconnexion) — le budget par défaut (10 s) est trop court.
    """
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="sse_stream", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    url = f"{settings.hub_api_internal_url}/api/events/stream"
    try:
        # Le flux SSE du Hub n'accepte que des tokens USER (type=user) —
        # on consomme donc avec le token de l'appelant (le front app fait pareil),
        # pas avec le token M2M de l'app. Le ping Hub arrive ~15s : la lecture
        # du premier événement a donc un plancher de 20s.
        read_timeout = max(ctx.timeout_s, SSE_READ_FLOOR_S)
        headers = {"Authorization": ctx.admin_token,
                   "X-Slug": settings.APP_SLUG, "Accept": "text/event-stream"}
        async with httpx.AsyncClient(timeout=read_timeout + 2.0) as client:
            first = await asyncio.wait_for(_read_first_event(client, url, headers),
                                           timeout=read_timeout)
            # Reconnexion : une 2ᵉ ouverture immédiate doit aboutir aussi.
            await asyncio.wait_for(_read_first_event(client, url, headers),
                                   timeout=read_timeout)
        return _done("pass", {"first_event": first.strip().splitlines()[0],
                              "reconnected": True})
    except asyncio.TimeoutError:
        return _done("fail", {"timeout": True, "url": url})
    except Exception as exc:
        return _done("fail", {"error": repr(exc), "url": url})


# Override du budget runner (ping Hub ~15 s par connexion, x2)
sse_stream_check.check_timeout = 45.0
