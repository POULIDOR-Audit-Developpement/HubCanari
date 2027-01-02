"""Endpoints /api/validation — auth admin, profils safe/full, rapport persistant."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from hub_socle.config import get_settings

from validation import runner as runner_module


async def _noop_check(ctx):
    from validation.models import CheckResult
    return CheckResult(check="noop", status="pass", severity="critical",
                       mode="safe", duration_ms=1, details={})


@pytest.fixture
def full_forbidden(monkeypatch):
    """VALIDATION_ALLOW_FULL=false (l'env de test la met à true)."""
    monkeypatch.setenv("VALIDATION_ALLOW_FULL", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class TestValidationEndpoints:
    async def test_run_requires_admin(self, authenticated_client):
        resp = await authenticated_client.post("/api/validation/run")
        assert resp.status_code == 403

    async def test_run_safe_returns_report(self, admin_client, monkeypatch):
        monkeypatch.setattr(runner_module, "CHECKS", [("safe", "critical", _noop_check)])
        resp = await admin_client.post("/api/validation/run")
        assert resp.status_code == 200
        body = resp.json()
        assert body["profile"] == "safe"
        assert "results" in body and "summary" in body
        assert body["summary"]["pass"] == 1

    async def test_run_full_forbidden_when_not_allowed(self, admin_client, full_forbidden):
        resp = await admin_client.post("/api/validation/run?profile=full")
        assert resp.status_code == 403

    async def test_report_after_run(self, admin_client, monkeypatch):
        monkeypatch.setattr(runner_module, "CHECKS", [("safe", "critical", _noop_check)])
        await admin_client.post("/api/validation/run")
        resp = await admin_client.get("/api/validation/report")
        assert resp.status_code == 200
        assert resp.json()["profile"] == "safe"

    async def test_report_404_before_any_run(self, admin_client):
        runner_module._last_report = None
        resp = await admin_client.get("/api/validation/report")
        assert resp.status_code == 404
