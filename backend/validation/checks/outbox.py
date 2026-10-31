"""Check outbox — remise EFFECTIVE : enqueue garanti vers le pair puis polling
de la table outbox jusqu'au statut RÉEL du worker socle :
`pending → in_progress → delivered` (jamais "sent") ; `failed` ⇒ fail immédiat.
"""
import asyncio
import time

from sqlalchemy import select
from hub_socle.database import get_db
from hub_socle.hub_client import hub_client
from hub_socle.models_core import OutboxMessage

from validation.models import CheckResult

POLL_INTERVAL_S = 0.5


async def outbox_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="outbox", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    async def _read_status(msg_id: int) -> str:
        gen = get_db()
        try:
            session = await gen.__anext__()
            row = (await session.execute(
                select(OutboxMessage).where(OutboxMessage.id == msg_id))).scalar_one_or_none()
            return row.status if row else "missing"
        finally:
            await gen.aclose()

    try:
        service = await hub_client.get_service_by_slug(ctx.peer_slug)
        if service is None:
            # Pair absent : la remise réelle ne peut pas être exercée (warn —
            # le banc --with-telephonie la couvre en conditions complètes).
            return _done("warn", {"reason": f"pair {ctx.peer_slug} absent de la découverte",
                                  "peer": ctx.peer_slug})
        msg_id = await hub_client.call_discovered_service_with_guarantee(
            ctx.peer_slug, "/api/m2m/stats", method="GET", payload=None)
        if not msg_id:
            return _done("fail", {"error": "enqueue outbox sans id (guarantee)",
                                  "peer": ctx.peer_slug})

        # Timeout interne < budget runner (I2 review) : le check garde la main
        # sur son propre verdict au lieu de se faire couper en fail générique.
        deadline = time.monotonic() + max(ctx.timeout_s * 0.8, 1.0)
        last_status = "unknown"
        while time.monotonic() < deadline:
            last_status = await _read_status(msg_id)
            if last_status == "delivered":
                return _done("pass", {"msg_id": msg_id, "peer": ctx.peer_slug})
            if last_status == "failed":
                return _done("fail", {"msg_id": msg_id, "last_status": "failed",
                                      "peer": ctx.peer_slug})
            await asyncio.sleep(POLL_INTERVAL_S)
        return _done("fail", {"msg_id": msg_id, "last_status": last_status,
                              "error": "message non délivré dans le délai"})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})


# Override budget runner : discovery + poll de remise effective.
outbox_check.check_timeout = 30.0
