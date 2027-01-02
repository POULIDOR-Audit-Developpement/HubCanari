"""Checks registration + socle_parity — via /api/health (app self-sondée)."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from httpx import ASGITransport, AsyncClient
from hub_socle.config import get_settings
from hub_socle import __version__ as socle_version

from validation.checks.registration import registration_check
from validation.checks.socle_parity import socle_parity_check
from validation.models import ValidationContext


@pytest.fixture
async def ctx(app_with_db) -> ValidationContext:
    """Contexte avec un client httpx self-branché sur l'app (fermé en sortie).

    Le lifespan offline (register échoué) ne pose pas app.state.socle_version ;
    en prod sain le lifespan le fixe — on simule cette assignation ici.
    """
    app_with_db.state.socle_version = socle_version
    async with AsyncClient(transport=ASGITransport(app=app_with_db),
                           base_url="http://test") as ac:
        yield ValidationContext(profile="safe", peer_slug="telephonie-test",
                                admin_token="Bearer x", http=ac, timeout_s=5.0)


class TestRegistrationCheck:
    async def test_registered_when_hub_connected(self, app_with_db, ctx):
        app_with_db.state.is_registered = True
        result = await registration_check(ctx)
        assert result.status == "pass", result.details

    async def test_unregistered_fails(self, app_with_db, ctx):
        app_with_db.state.is_registered = False
        result = await registration_check(ctx)
        assert result.status == "fail"
        assert result.details.get("hub_connected") is False


class TestSocleParityCheck:
    async def test_parity_pass_when_aligned(self, ctx):
        result = await socle_parity_check(ctx)
        assert result.status == "pass", result.details
        assert result.details["image"] == socle_version

    async def test_parity_fails_when_env_desaligned(self, ctx, monkeypatch):
        monkeypatch.setenv("APP_SOCLE_VERSION", "9.9.9")
        get_settings.cache_clear()
        try:
            result = await socle_parity_check(ctx)
            assert result.status == "fail"
            assert result.details["env"] == "9.9.9"
            assert result.details["image"] == socle_version
        finally:
            get_settings.cache_clear()


class TestChecksRegistry:
    def test_safe_checks_registered(self):
        from validation import checks as checks_pkg
        from validation import runner as runner_module
        assert len(runner_module.CHECKS) >= 9
        modes = {mode for mode, _, _ in runner_module.CHECKS}
        assert modes == {"safe", "full"}  # 6 safe + 6 full (Task 6)
