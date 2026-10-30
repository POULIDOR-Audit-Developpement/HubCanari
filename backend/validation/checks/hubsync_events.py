"""Check hubsync_events — émission d'un événement métier vers le consumer
hubsync via outbox garantie. Consumer absent => `warn` (le banc n'boot pas
d'app hubsync ; sévérité warn jamais critical).
"""
import time

from hub_socle.hub_client import hub_client
from hub_socle.models_core import OutboxMessage  # noqa: F401 (contrat payload)

from validation.models import CheckResult

HUBSYNC_SLUG = "hubsync"


async def hubsync_events_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="hubsync_events", status=status, severity="warn",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    try:
        service = await hub_client.get_service_by_slug(HUBSYNC_SLUG)
        if service is None:
            return _done("warn", {"reason": f"consumer {HUBSYNC_SLUG!r} absent de la découverte"})
        msg_id = await hub_client.call_discovered_service_with_guarantee(
            HUBSYNC_SLUG, "/api/events", method="POST",
            payload={"type": "canary_item", "source": "canary-socle",
                     "emitted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        if not msg_id:
            return _done("warn", {"reason": "enqueue sans id", "consumer": HUBSYNC_SLUG})
        return _done("pass", {"consumer": HUBSYNC_SLUG, "msg_id": msg_id})
    except Exception as exc:
        return _done("warn", {"reason": repr(exc)})
