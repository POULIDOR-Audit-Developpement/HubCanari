"""Check 14 — messagerie Hub : lifecycle complet user-side.
Envoi M2M (priorité warning) → badge non-lus → GET /me → read receipt →
badge décrémenté → is_read. JWT user (le token de l'appelant admin).
"""
import time

from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from validation.checks._hub import hub_login, hub_request
from validation.models import CheckResult


async def messages_lifecycle_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="messages_lifecycle", status=status,
                           severity="critical", mode="full",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    settings = get_settings()
    title = f"[canary] lifecycle {time.strftime('%H:%M:%S')}"
    try:
        # Le destinataire lit avec SON token (badge/me/read sont user-side)
        recipient_token = await hub_login(settings.NOTIF_TEST_USER,
                                          settings.VALIDATION_TEST_USER_PASSWORD)
        if not recipient_token:
            return _done("fail", {"stage": "login-recipient"})
        _, payload = await hub_request("GET", "/api/messages/me/unread-count",
                                       recipient_token, timeout=ctx.timeout_s)
        badge_before = (payload or {}).get("count", 0) if isinstance(payload, dict) else 0

        # m2m/send EXIGE un service account (403 pour un user) → envoi M2M ;
        # les étapes suivantes (badge/me/read) sont user-side (JWT user).
        sent = await hub_client.send_user_message(
            [settings.NOTIF_TEST_USER], title, body="validation lifecycle",
            priority="warning")
        if not sent or not isinstance(sent, dict) or sent.get("sent", 0) < 1:
            return _done("fail", {"stage": "send", "resp": str(sent)[:200]})

        status_code, messages = await hub_request("GET", "/api/messages/me",
                                                  recipient_token,
                                                  timeout=ctx.timeout_s)
        messages = messages if isinstance(messages, list) else []
        ours = next((m for m in messages if isinstance(m, dict)
                     and m.get("title") == title), None)
        if not ours:
            return _done("fail", {"stage": "list", "error": "message introuvable",
                                  "count": len(messages)})
        if ours.get("priority") != "warning":
            return _done("fail", {"stage": "list",
                                  "error": f"priorité {ours.get('priority')!r}"})

        status_code, read = await hub_request(
            "POST", f"/api/messages/{ours['id']}/read", recipient_token,
            timeout=ctx.timeout_s)
        read_status = read.get("status") if isinstance(read, dict) else None
        _, payload = await hub_request("GET", "/api/messages/me/unread-count",
                                       recipient_token, timeout=ctx.timeout_s)
        badge_after = (payload or {}).get("count", 0) if isinstance(payload, dict) else 0

        if read_status != "read":
            return _done("fail", {"stage": "read", "read_status": read_status})
        if badge_after != badge_before:
            return _done("fail", {"stage": "badge",
                                  "before": badge_before, "after": badge_after})
        return _done("pass", {"badge_before": badge_before,
                              "badge_after": badge_after,
                              "read_status": read_status,
                              "priority": ours.get("priority")})
    except Exception as exc:
        return _done("fail", {"error": repr(exc)})
