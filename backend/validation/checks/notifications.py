"""Check notifications — envoi M2M réel (POST /api/messages/m2m/send) vers
l'utilisateur de test (full, banc uniquement — jamais sur prod).
"""
import time

from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.models import CheckResult


async def notifications_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="notifications", status=status, severity="critical",
                           mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    try:
        resp = await hub_client.send_user_message(
            [settings.NOTIF_TEST_USER],
            "[canary-socle] validation du socle",
            body=f"Message de validation (profil {ctx.profile}) à {time.strftime('%H:%M:%S')}",
            priority="info",
        )
        if not resp or resp.get("sent", 0) < 1:
            return _done("fail", {"error": f"envoi non confirmé: {resp!r}",
                                  "target": settings.NOTIF_TEST_USER})
        return _done("pass", {"sent": resp.get("sent"),
                              "target": settings.NOTIF_TEST_USER,
                              "sender_app": resp.get("sender_app")})
    except Exception as exc:
        return _done("fail", {"error": repr(exc), "target": settings.NOTIF_TEST_USER})
