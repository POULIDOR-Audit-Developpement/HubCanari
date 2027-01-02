"""Check 15 — flow OIDC COMPLET exercé de bout en bout contre le fake hub
(contrats fidèles : cookie `hub_oidc_session`, authorize 302 + code one-shot,
token exchange avec secret, userinfo Bearer OIDC_ACCESS)."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from hub_socle.config import get_settings

import main  # noqa: F401
from validation.models import ValidationContext


class TestOidcFullCheck:
    async def test_secret_missing_fails_fast(self, monkeypatch):
        monkeypatch.setenv("VALIDATION_OIDC_CLIENT_SECRET", "")
        get_settings.cache_clear()
        try:
            from validation.checks.oidc_full import oidc_full_check
            ctx = ValidationContext(profile="full", peer_slug="x",
                                    admin_token="", http=None, timeout_s=5.0)
            result = await oidc_full_check(ctx)
            assert result.status == "fail"
            assert "secret" in result.details["error"]
        finally:
            get_settings.cache_clear()

    async def test_full_flow_reaches_userinfo(self, monkeypatch):
        """Login (cookie) → authorize 302 + code → token exchange (secret) →
        userinfo 200 avec sub. Tout le check, en HTTP réel."""
        from tests.metier.fake_hub import build_fake_hub_app, serve_fake_hub
        server, task, url = await serve_fake_hub(build_fake_hub_app({"keys": []}))
        monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                            property(lambda self: url))
        monkeypatch.setenv("VALIDATION_OIDC_USERNAME", "admin")
        monkeypatch.setenv("VALIDATION_OIDC_PASSWORD", "banc-admin-password")
        monkeypatch.setenv("VALIDATION_OIDC_CLIENT_SECRET", "test-secret")
        monkeypatch.setenv("APP_HOST", "127.0.0.1")
        monkeypatch.setenv("API_PORT", "19999")
        get_settings.cache_clear()
        try:
            from validation.checks.oidc_full import oidc_full_check
            ctx = ValidationContext(profile="full", peer_slug="x",
                                    admin_token="", http=None, timeout_s=5.0)
            result = await oidc_full_check(ctx)
            assert result.status == "pass", result.details
            assert result.details["sub"] == "user-fake-sub"
            assert result.details["preferred_username"] == "admin"
        finally:
            server.should_exit = True
            await task
            get_settings.cache_clear()

    async def test_bad_secret_fails_at_token_stage(self, monkeypatch):
        from tests.metier.fake_hub import build_fake_hub_app, serve_fake_hub
        server, task, url = await serve_fake_hub(build_fake_hub_app({"keys": []}))
        monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                            property(lambda self: url))
        monkeypatch.setenv("VALIDATION_OIDC_USERNAME", "admin")
        monkeypatch.setenv("VALIDATION_OIDC_PASSWORD", "banc-admin-password")
        monkeypatch.setenv("VALIDATION_OIDC_CLIENT_SECRET", "MAUVAIS-SECRET")
        monkeypatch.setenv("APP_HOST", "127.0.0.1")
        monkeypatch.setenv("API_PORT", "19999")
        get_settings.cache_clear()
        try:
            from validation.checks.oidc_full import oidc_full_check
            ctx = ValidationContext(profile="full", peer_slug="x",
                                    admin_token="", http=None, timeout_s=5.0)
            result = await oidc_full_check(ctx)
            assert result.status == "fail"
            assert result.details.get("stage") == "token"
        finally:
            server.should_exit = True
            await task
            get_settings.cache_clear()
