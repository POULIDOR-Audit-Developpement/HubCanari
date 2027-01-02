"""Checks full (banc) — sso_flow, sse_stream, notifications, backup_restore,
outbox, hubsync_events. Chacun contre de vrais appels HTTP (fake hub / self).
"""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient
from hub_socle.config import get_settings
from hub_socle.hub_client import DiscoveredService, hub_client
from sqlalchemy import select

import main  # noqa: F401  # register_settings_extra
from tests.metier.fixtures_rsa import make_rsa_jwks
from tests.metier.fake_hub import build_fake_hub_app, serve_fake_hub
from validation.models import CheckResult, ValidationContext

PEER = "telephonie-test"


@pytest.fixture
async def hub(monkeypatch, tmp_path):
    """Fake hub events + URL settings patchée + fetch/get_m2m_token mockés."""
    jwks, _ = make_rsa_jwks("kid-hub")
    server, task, url = await serve_fake_hub(build_fake_hub_app(jwks))
    monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                        property(lambda self: url))
    monkeypatch.setattr(hub_client, "fetch_jwks", AsyncMock(return_value=jwks))
    monkeypatch.setattr(hub_client, "get_m2m_token", AsyncMock(return_value="test-m2m-token"))
    get_settings.cache_clear()
    yield SimpleNamespace(url=url, app=server.config.app)
    server.should_exit = True
    await task
    get_settings.cache_clear()


@pytest.fixture
async def hub_silent(monkeypatch, tmp_path):
    jwks, _ = make_rsa_jwks("kid-hub")
    server, task, url = await serve_fake_hub(build_fake_hub_app(jwks, sse_mode="silent"))
    monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                        property(lambda self: url))
    monkeypatch.setattr(hub_client, "get_m2m_token", AsyncMock(return_value="test-m2m-token"))
    get_settings.cache_clear()
    yield SimpleNamespace(url=url)
    server.should_exit = True
    await task
    get_settings.cache_clear()


def make_ctx(profile: str = "full", timeout_s: float = 5.0) -> ValidationContext:
    return ValidationContext(profile=profile, peer_slug=PEER, admin_token="",
                             http=None, timeout_s=timeout_s)


async def self_ctx(app_with_db, token="Bearer mock_admin_token") -> ValidationContext:
    ac = AsyncClient(transport=ASGITransport(app=app_with_db), base_url="http://test",
                     headers={"Authorization": token})
    return ValidationContext(profile="full", peer_slug=PEER, admin_token=token,
                             http=ac, timeout_s=5.0)


class TestSsoFlow:
    async def test_safe_discovery_pass(self, hub):
        from validation.checks.sso_flow import sso_flow_check
        result = await sso_flow_check(make_ctx(profile="safe"))
        assert result.status == "pass", result.details
        assert result.details.get("issuer")
        assert "authorize_status" not in result.details  # part passive en safe

    async def test_unjoinable_hub_fails(self, monkeypatch):
        monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                            property(lambda self: "http://127.0.0.1:1"))
        get_settings.cache_clear()
        try:
            from validation.checks.sso_flow import sso_flow_check
            result = await sso_flow_check(make_ctx(timeout_s=2.0))
            assert result.status == "fail"
        finally:
            get_settings.cache_clear()

    async def test_full_authorize_guarded_by_session(self, hub):
        """Le fake hub (fidèle au Hub réel) exige le cookie de session pour
        authorize → sans session : 401 (garde vivante). Le flow COMPLET avec
        cookie/code/token est couvert par test_check_oidc_full."""
        from validation.checks.sso_flow import sso_flow_check
        result = await sso_flow_check(make_ctx())
        assert result.status == "pass", result.details
        assert result.details.get("authorize_status") == 401
        assert result.details.get("authorize_redirect") is False


class TestSseStream:
    async def test_stream_and_reconnect(self, hub):
        from validation.checks.sse_stream import sse_stream_check
        result = await sse_stream_check(make_ctx())
        assert result.status == "pass", result.details
        assert result.details.get("reconnected") is True

    async def test_silent_stream_times_out(self, hub_silent, monkeypatch):
        """Review Focus #3 : flux muet → fail timeout (jamais de hang).
        Plancher de lecture réduit à 0,5 s pour un test rapide (I3 review)."""
        import validation.checks.sse_stream as sse_module
        monkeypatch.setattr(sse_module, "SSE_READ_FLOOR_S", 0.5)
        from validation.checks.sse_stream import sse_stream_check
        result = await sse_stream_check(make_ctx(timeout_s=0.3))
        assert result.status == "fail"
        assert result.details.get("timeout") is True


class TestNotifications:
    async def test_send_and_receive(self, hub):
        from validation.checks.notifications import notifications_check
        result = await notifications_check(make_ctx())
        assert result.status == "pass", result.details
        sent = hub.app.state.received[-1]
        assert sent["payload"]["target_usernames"] == [get_settings().NOTIF_TEST_USER]
        assert sent["authorization"].startswith("Bearer ")


class TestBackupRestore:
    async def test_roundtrip_ok(self, app_with_db, mock_hub_auth):
        from tests.conftest import create_mock_token
        mock_hub_auth.decode_token.return_value = create_mock_token(
            username="root", app_role="admin")
        from validation.checks.backup_restore import backup_restore_check
        ctx = await self_ctx(app_with_db)
        try:
            result = await backup_restore_check(ctx)
            assert result.status == "pass", result.details
            assert result.details.get("errors") == 0
        finally:
            await ctx.http.aclose()

    async def test_corrupt_zip_fails_cleanly(self, app_with_db, mock_hub_auth):
        """Review Focus #4 : ZIP corrompu → fail avec détail, pas d'exception non gérée."""
        from tests.conftest import create_mock_token
        mock_hub_auth.decode_token.return_value = create_mock_token(
            username="root", app_role="admin")
        from validation.checks.backup_restore import backup_restore_check
        ctx = await self_ctx(app_with_db)
        try:
            ctx.corrupt_payload = b"ceci n'est pas un zip"
            result = await backup_restore_check(ctx)
            assert result.status == "fail"
            assert result.details.get("stage") == "restore"
        finally:
            await ctx.http.aclose()


class TestOutbox:
    async def test_delivered_pass(self, app_with_db, db, monkeypatch):
        """Vocabulaire RÉEL du worker socle : pending → in_progress → delivered
        (jamais "sent" — C1 review)."""
        monkeypatch.setattr(hub_client, "get_service_by_slug",
                            AsyncMock(return_value=_svc(PEER)))
        monkeypatch.setattr(hub_client, "call_discovered_service_with_guarantee",
                            AsyncMock(return_value=1))
        # seed : message #1 délivré par le worker (statut réel "delivered")
        from hub_socle.models_core import OutboxMessage
        async with db() as session:
            session.add(OutboxMessage(id=1, target_url="http://pair/api/m2m/stats",
                                      method="GET", status="delivered"))
            await session.commit()
        # injection de la session test (dependency injection par monkeypatch)
        import validation.checks.outbox as outbox_module

        async def override_get_db():
            async with db() as session:
                yield session
        monkeypatch.setattr(outbox_module, "get_db", override_get_db)
        from validation.checks.outbox import outbox_check
        result = await outbox_check(make_ctx())
        assert result.status == "pass", result.details

    async def test_worker_failed_fails_fast(self, app_with_db, db, monkeypatch):
        """Worker → status `failed` : fail IMMÉDIAT avec last_error (pas d'attente)."""
        monkeypatch.setattr(hub_client, "get_service_by_slug",
                            AsyncMock(return_value=_svc(PEER)))
        monkeypatch.setattr(hub_client, "call_discovered_service_with_guarantee",
                            AsyncMock(return_value=3))
        from hub_socle.models_core import OutboxMessage
        async with db() as session:
            session.add(OutboxMessage(id=3, target_url="http://pair/api/m2m/stats",
                                      method="GET", status="failed",
                                      last_error="connect timeout"))
            await session.commit()
        import validation.checks.outbox as outbox_module

        async def override_get_db():
            async with db() as session:
                yield session
        monkeypatch.setattr(outbox_module, "get_db", override_get_db)
        from validation.checks.outbox import outbox_check
        result = await outbox_check(make_ctx())
        assert result.status == "fail"
        assert result.details.get("last_status") == "failed"

    async def test_stuck_pending_fails(self, app_with_db, db, monkeypatch):
        """Statut initial réel `pending` resté en l'état → fail après budget."""
        monkeypatch.setattr(hub_client, "get_service_by_slug",
                            AsyncMock(return_value=_svc(PEER)))
        monkeypatch.setattr(hub_client, "call_discovered_service_with_guarantee",
                            AsyncMock(return_value=2))
        from hub_socle.models_core import OutboxMessage
        async with db() as session:
            session.add(OutboxMessage(id=2, target_url="http://pair/api/m2m/stats",
                                      method="GET", status="pending"))
            await session.commit()
        import validation.checks.outbox as outbox_module

        async def override_get_db():
            async with db() as session:
                yield session
        monkeypatch.setattr(outbox_module, "get_db", override_get_db)
        from validation.checks.outbox import outbox_check
        result = await outbox_check(make_ctx(timeout_s=1.0))
        assert result.status == "fail"
        assert result.details.get("last_status") == "pending"


class TestHubsyncEvents:
    async def test_consumer_absent_warn(self, hub, monkeypatch):
        monkeypatch.setattr(hub_client, "get_service_by_slug", AsyncMock(return_value=None))
        from validation.checks.hubsync_events import hubsync_events_check
        result = await hubsync_events_check(make_ctx())
        assert result.status == "warn"
        assert "absent" in result.details.get("reason", "")

    async def test_consumer_present_pass(self, hub, monkeypatch):
        monkeypatch.setattr(hub_client, "get_service_by_slug",
                            AsyncMock(return_value=_svc("hubsync")))
        monkeypatch.setattr(hub_client, "call_discovered_service_with_guarantee",
                            AsyncMock(return_value=10))
        from validation.checks.hubsync_events import hubsync_events_check
        result = await hubsync_events_check(make_ctx())
        assert result.status == "pass", result.details
        assert result.details.get("msg_id") == 10


def _svc(slug: str) -> DiscoveredService:
    return DiscoveredService(slug=slug, name=slug, api_url=f"http://{slug}:46900",
                             description="x", ip="127.0.0.1", api_port=46900,
                             frontend_port=46950, frontend_url="", version="1",
                             registered_at="", last_seen="")
