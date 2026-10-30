"""Checks M2M — discovery (présence des voisins) et appel réel du pair.

Review Focus #2 : pair ABSENT → m2m_call retourne `warn` (jamais fail ni exception).
"""
from unittest.mock import AsyncMock

import httpx
import pytest
import main  # noqa: F401  # register_settings_extra (M2M_PEER_SLUG) + cache_clear
from hub_socle.config import get_settings
from hub_socle.hub_client import DiscoveredService

from validation.models import ValidationContext


def _svc(slug: str) -> DiscoveredService:
    return DiscoveredService(slug=slug, name=slug, api_url=f"http://{slug}:46900",
                             description="pair de test", ip="127.0.0.1",
                             api_port=46900, frontend_port=46950, frontend_url="",
                             version="1.0.0", registered_at="", last_seen="")


@pytest.fixture
def ctx():
    return ValidationContext(profile="safe",
                             peer_slug=get_settings().M2M_PEER_SLUG,
                             admin_token="Bearer x", http=None, timeout_s=5.0)


class TestM2mDiscovery:
    async def test_peer_visible_pass(self, ctx, monkeypatch):
        monkeypatch.setattr(hub_client_ref(), "discover_services",
                            AsyncMock(return_value={ctx.peer_slug: _svc(ctx.peer_slug)}))
        from validation.checks.m2m_discovery import m2m_discovery_check
        result = await m2m_discovery_check(ctx)
        assert result.status == "pass", result.details
        assert ctx.peer_slug in result.details["peers"]

    async def test_no_discovery_fails(self, ctx, monkeypatch):
        monkeypatch.setattr(hub_client_ref(), "discover_services", AsyncMock(return_value={}))
        from validation.checks.m2m_discovery import m2m_discovery_check
        result = await m2m_discovery_check(ctx)
        assert result.status == "fail"


class TestM2mCall:
    async def test_call_ok_pass(self, ctx, monkeypatch):
        monkeypatch.setattr(hub_client_ref(), "call_discovered_service",
                            AsyncMock(return_value={"ok": True}))
        from validation.checks.m2m_call import m2m_call_check
        result = await m2m_call_check(ctx)
        assert result.status == "pass", result.details

    async def test_peer_absent_warn_not_fail(self, ctx, monkeypatch):
        """Le pair est injoignable → warn (le Hub de prod n'a pas toujours le pair)."""
        def _raise(*a, **k):
            raise httpx.ConnectError("peer down")
        monkeypatch.setattr(hub_client_ref(), "call_discovered_service",
                            AsyncMock(side_effect=_raise))
        from validation.checks.m2m_call import m2m_call_check
        result = await m2m_call_check(ctx)
        assert result.status == "warn"
        assert "error" in result.details

    async def test_none_response_warn(self, ctx, monkeypatch):
        monkeypatch.setattr(hub_client_ref(), "call_discovered_service",
                            AsyncMock(return_value=None))
        from validation.checks.m2m_call import m2m_call_check
        result = await m2m_call_check(ctx)
        assert result.status == "warn"


def hub_client_ref():
    from hub_socle.hub_client import hub_client
    return hub_client
