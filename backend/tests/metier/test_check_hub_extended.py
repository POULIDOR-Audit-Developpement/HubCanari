"""Checks Hub étendus (13-20) — contrats réels, mocks ciblés sur le seam
`hub_request` (JWT user admin ; le M2M est refusé sur ces endpoints).

13 backup_hub · 14 messages_lifecycle · 16 hub_health_view · 17 file_transfert ·
18 registry_advanced · 19 audit_trail · 20 user_profiles
(15 oidc_full : test_check_oidc_full.py — vrai flow cookie contre fake hub.)
"""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from unittest.mock import AsyncMock

from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

import main  # noqa: F401
from validation.models import ValidationContext

PEER = "telephonie-test"
AM = AsyncMock
ADMIN_TOKEN = "Bearer admin-tok"


def make_ctx(profile: str = "full") -> ValidationContext:
    return ValidationContext(profile=profile, peer_slug=PEER, admin_token=ADMIN_TOKEN,
                             http=None, timeout_s=5.0)


@pytest.fixture
def ctx():
    return make_ctx()


def _router(routes: dict, calls: list):
    """fake hub_request : routes {(method, endpoint_prefix): fn(**kw) -> body}.

    Retourne (status, body) ; lève AssertionError sur route inconnue."""
    async def fake_hub_request(method, endpoint, token=ADMIN_TOKEN, **kw):
        calls.append({"method": method, "endpoint": endpoint, "token": token, **kw})
        assert token == ADMIN_TOKEN, f"token inattendu: {token!r}"
        for (m, prefix), fn in routes.items():
            if method == m and endpoint.startswith(prefix):
                body = fn(**kw) if fn else {}
                return 200, body
        raise AssertionError(f"appel inattendu {method} {endpoint}")
    return AsyncMock(side_effect=fake_hub_request)


class TestBackupHubCheck:
    """13 — sauvegarde STOCKÉE SUR LE HUB : sync-to-hub → liste Hub → sync-from-hub."""

    async def test_roundtrip_via_hub(self, ctx, monkeypatch):
        from validation.checks.backup_hub import backup_hub_check
        calls = []

        async def fake_self(app, token, method, path, json_body=None):
            calls.append({"self": path})
            if method == "POST" and path == "/api/admin/sync-to-hub":
                return 200, {"success": True, "backup_id": "bk-123"}
            return 200, {"success": True, "errors": [], "total_imported": 3}

        routes = {( "GET", f"/api/apps/{get_settings().APP_SLUG}/backup"):
                  lambda **k: {"backups": [{"backup_id": "bk-123"}], "total": 1}}
        monkeypatch.setattr("validation.checks.backup_hub.hub_request",
                            _router(routes, calls))
        monkeypatch.setattr("validation.checks.backup_hub._self_request",
                            AsyncMock(side_effect=fake_self))
        result = await backup_hub_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["backup_id"] == "bk-123"
        assert result.details["hub_backups"] >= 1
        assert any(c.get("self") == "/api/admin/sync-to-hub" for c in calls)
        assert any(c.get("self") == "/api/admin/sync-from-hub" for c in calls)

    async def test_restore_errors_fail(self, ctx, monkeypatch):
        from validation.checks.backup_hub import backup_hub_check

        async def fake_self(app, token, method, path, json_body=None):
            if "sync-to-hub" in path:
                return 200, {"success": True, "backup_id": "bk-1"}
            return 200, {"success": False, "errors": ["table X invalide"]}

        routes = {("GET", f"/api/apps/{get_settings().APP_SLUG}/backup"):
                  lambda **k: {"backups": [{"backup_id": "bk-1"}], "total": 1}}
        monkeypatch.setattr("validation.checks.backup_hub.hub_request",
                            _router(routes, []))
        monkeypatch.setattr("validation.checks.backup_hub._self_request",
                            AsyncMock(side_effect=fake_self))
        result = await backup_hub_check(ctx)
        assert result.status == "fail"
        assert result.details["errors"]


class TestMessagesLifecycleCheck:
    """14 — messagerie : envoi M2M → badge → lecture → badge décrémenté."""

    async def test_full_lifecycle(self, ctx, monkeypatch):
        from validation.checks.messages_lifecycle import messages_lifecycle_check

        state = {"unread": 1, "title": None}
        routes = {
            ("GET", "/api/messages/me/unread-count"):
                lambda **k: {"count": state["unread"]},
            ("GET", "/api/messages/me"):
                lambda **k: [{"id": 42, "title": state["title"],
                              "is_read": False, "priority": "warning"}],
            ("POST", "/api/messages/42/read"):
                lambda **k: (state.update(unread=state["unread"] - 1),
                             {"status": "read"})[1],
        }
        async def fake_login(username, password):
            return "banc-test-token"

        monkeypatch.setattr("validation.checks.messages_lifecycle.hub_login",
                            AsyncMock(side_effect=fake_login))
        async def fake_hub_request(method, endpoint, token, **kw):
            # routes user-side : le DESTINATAIRE (banc-test), pas l'admin
            assert token == "banc-test-token", token
            for (m, prefix), fn in routes.items():
                if method == m and endpoint.startswith(prefix):
                    return 200, fn(**kw)
            raise AssertionError(f"appel inattendu {method} {endpoint}")

        monkeypatch.setattr("validation.checks.messages_lifecycle.hub_request",
                            AsyncMock(side_effect=fake_hub_request))
        # l'envoi est M2M (send_user_message) — mocké ici
        monkeypatch.setattr(hub_client, "send_user_message",
                            AM(side_effect=lambda targets, title, **k:
                               (state.update(title=title, unread=state["unread"] + 1),
                                {"sent": 1, "message_ids": [42]})[1]))
        result = await messages_lifecycle_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["badge_after"] == result.details["badge_before"]
        assert result.details["read_status"] == "read"


class TestHubHealthViewCheck:
    """16 — le Hub sonde l'app en HTTP : elle apparaît `online` côté Hub."""

    async def test_app_online(self, ctx, monkeypatch):
        from validation.checks.hub_health_view import hub_health_view_check
        slug = get_settings().APP_SLUG
        routes = {("GET", "/api/apps/health"):
                  lambda **k: {"apps": [{"slug": slug, "status": "online",
                                         "latency_ms": 12}],
                               "summary": {"online": 1, "total": 1}}}
        monkeypatch.setattr("validation.checks.hub_health_view.hub_request",
                            _router(routes, []))
        result = await hub_health_view_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["status"] == "online"

    async def test_app_offline_fails(self, ctx, monkeypatch):
        from validation.checks.hub_health_view import hub_health_view_check
        slug = get_settings().APP_SLUG
        routes = {("GET", "/api/apps/health"):
                  lambda **k: {"apps": [{"slug": slug, "status": "offline"}],
                               "summary": {"online": 0, "total": 1}}}
        monkeypatch.setattr("validation.checks.hub_health_view.hub_request",
                            _router(routes, []))
        result = await hub_health_view_check(ctx)
        assert result.status == "fail"


class TestRegistryAdvancedCheck:
    """18 — groupe + catégorie posés sur l'app, relus depuis le registre."""

    async def test_group_and_category(self, ctx, monkeypatch):
        from validation.checks.registry_advanced import registry_advanced_check
        slug = get_settings().APP_SLUG
        routes = {
            ("POST", "/api/app-groups/"):
                lambda **k: {"id": 7, "name": k["json_body"]["name"]},
            ("PATCH", "/api/apps/159"):
                lambda **k: {"id": 159, "slug": slug},
            ("GET", "/api/apps/"):
                lambda **k: [{"id": 159, "slug": slug, "category": "validation",
                              "group_id": 7}],
        }
        monkeypatch.setattr("validation.checks.registry_advanced.hub_request",
                            _router(routes, []))
        monkeypatch.setattr("validation.checks.registry_advanced.fetch_app_id",
                            AM(return_value=159))
        result = await registry_advanced_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["category"] == "validation"


class TestAuditTrailCheck:
    """19 — les actions du canari sont tracées dans l'audit Hub."""

    async def test_approve_app_audited(self, ctx, monkeypatch):
        from validation.checks.audit_trail import audit_trail_check
        slug = get_settings().APP_SLUG
        routes = {("GET", "/api/audit/logs"):
                  lambda **k: {"logs": [{"action": "replace_app", "target": slug}],
                               "total_count": 1}}
        monkeypatch.setattr("validation.checks.audit_trail.hub_request",
                            _router(routes, []))
        result = await audit_trail_check(ctx)
        assert result.status == "pass", result.details

    async def test_missing_trace_fails(self, ctx, monkeypatch):
        from validation.checks.audit_trail import audit_trail_check
        routes = {("GET", "/api/audit/logs"): lambda **k: {"logs": [], "total_count": 0}}
        monkeypatch.setattr("validation.checks.audit_trail.hub_request",
                            _router(routes, []))
        result = await audit_trail_check(ctx)
        assert result.status == "fail"


class TestUserProfilesCheck:
    """20 — profil (rôle viewer sur l'app) appliqué à l'utilisateur de test,
    visible dans GET /api/auth/me de ce user."""

    async def test_profile_applied_and_visible(self, ctx, monkeypatch):
        from validation.checks.user_profiles import user_profiles_check
        slug = get_settings().APP_SLUG
        routes = {
            ("GET", "/api/apps/"):
                lambda **k: [{"id": 159, "slug": slug}],
            ("POST", "/api/profiles/5/apply"):
                lambda **k: {"updated_count": 1},
            ("POST", "/api/profiles/"):
                lambda **k: {"id": 5, "name": k["json_body"]["name"]},
            ("GET", "/api/users/"):
                lambda **k: [{"id": 9, "username": get_settings().NOTIF_TEST_USER}],
        }
        monkeypatch.setattr("validation.checks.user_profiles.hub_request",
                            _router(routes, []))

        async def fake_me(url, token):
            return {"applications": [{"slug": slug, "role": "viewer"}]}

        async def fake_login(url, username, password):
            return "banc-test-token"

        monkeypatch.setattr("validation.checks.user_profiles._get_with_token",
                            AsyncMock(side_effect=fake_me))
        monkeypatch.setattr("validation.checks.user_profiles._login_user",
                            AsyncMock(side_effect=fake_login))
        result = await user_profiles_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["role_seen"] == "viewer"


class TestFileTransfertCheck:
    """17 — transfert chunked socle (opt-in) : warn documenté si inactif."""

    async def test_disabled_warns(self, ctx, monkeypatch):
        monkeypatch.setenv("HUB_TRANSFERT_ENABLED", "false")
        get_settings.cache_clear()
        try:
            from validation.checks.file_transfert import file_transfert_check
            result = await file_transfert_check(ctx)
            assert result.status == "warn"
            assert "désactiv" in result.details["reason"]
        finally:
            get_settings.cache_clear()

    async def test_enabled_but_service_absent_warns(self, ctx, monkeypatch):
        monkeypatch.setenv("HUB_TRANSFERT_ENABLED", "true")
        get_settings.cache_clear()
        monkeypatch.setattr(hub_client, "get_service_by_slug",
                            AM(return_value=None))
        try:
            from validation.checks.file_transfert import file_transfert_check
            result = await file_transfert_check(ctx)
            assert result.status == "warn"
            assert "file-transfert" in result.details["reason"]
        finally:
            get_settings.cache_clear()
