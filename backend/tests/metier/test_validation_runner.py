"""Runner de validation — orchestration séquentielle, profils safe/full, timeout."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

import asyncio

from hub_socle.config import get_settings

from validation import runner as runner_module
from validation.models import CheckResult


def _res(name: str, status: str = "pass") -> CheckResult:
    return CheckResult(check=name, status=status, severity="critical",
                       mode="safe", duration_ms=5, details={})


async def ok_check(ctx):
    await asyncio.sleep(0.005)
    return _res("ok")


async def boom_check(ctx):
    raise RuntimeError("boom check")


async def sleepy_check(ctx):
    await asyncio.sleep(30)


@pytest.fixture
def app_instance(app_with_db):
    return app_with_db


class TestRunnerProfiles:
    async def test_safe_profile_runs_only_safe_checks(self, app_instance, monkeypatch):
        monkeypatch.setattr(runner_module, "CHECKS", [("safe", "critical", ok_check)])
        report = await runner_module.run_validation(app_instance, "safe", "tok")
        assert [r.check for r in report["results"]] == ["ok"]
        assert report["profile"] == "safe"
        assert report["summary"]["pass"] == 1
        assert report["summary"]["total"] == 1

    async def test_full_profile_runs_all_and_counts_fail(self, app_instance, monkeypatch):
        monkeypatch.setattr(runner_module, "CHECKS", [
            ("safe", "critical", ok_check),
            ("full", "critical", boom_check),
        ])
        report = await runner_module.run_validation(app_instance, "full", "tok")
        assert report["summary"]["fail"] == 1
        assert report["summary"]["pass"] == 1
        failed = [r for r in report["results"] if r.status == "fail"][0]
        assert failed.check == "boom"
        assert "boom check" in failed.details["error"]


class TestRunnerTimeout:
    async def test_timeout_kills_silent_check(self, app_instance, monkeypatch):
        monkeypatch.setenv("VALIDATION_CHECK_TIMEOUT", "0.2")
        get_settings.cache_clear()
        monkeypatch.setattr(runner_module, "CHECKS", [("safe", "critical", sleepy_check)])
        try:
            report = await runner_module.run_validation(app_instance, "safe", "tok")
        finally:
            get_settings.cache_clear()
        assert report["summary"]["fail"] == 1
        result = report["results"][0]
        assert result.details.get("timeout") is True
        assert result.status == "fail"
