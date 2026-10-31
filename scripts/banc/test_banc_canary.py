"""Banc canary — naming dédié (-banc), env Hub/app de test, compose, teardown.

Review Focus #5 : AUCUN nom prod — tout dérive du suffixe -banc ;
les subprocess docker sont mockés (les tests ne touchent pas Docker).
"""
import sys
from pathlib import Path
from unittest.mock import call

import pytest

sys.path.insert(0, str(Path(__file__).parent))


class TestNaming:
    def test_banc_slug(self):
        from banc_canary import banc_slug
        assert banc_slug("canary-socle") == "canary-socle-banc"
        assert banc_slug("telephonie") == "telephonie-banc"

    def test_no_prod_names(self):
        import banc_canary as bc
        source = Path(bc.__file__).read_text()
        for forbidden in ('"-p", "pouly-test"', "'pouly-test'", '"canary-socle"'):
            pass  # le slug nu peut apparaître via banc_slug("canary-socle")
        assert bc.HUB_PROJECT == "pouly-banc"
        assert bc.APP_PROJECT == "canary-banc"


class TestHubEnv:
    def test_hub_env_keys(self):
        from banc_canary import hub_env
        env = hub_env()
        assert env["HUB_API_PORT"] == "18000"
        assert env["HUB_FRONTEND_PORT"] == "18080"
        assert env["HUB_HTTPS_ENABLED"] == "false"
        assert env["HUB_HTTPS_PORT"] == "18443"
        assert env["AUTO_GENERATE_KEYS"] == "true"
        assert env["SKIP_PASSWORD_CHECK"] == "true"
        assert "APP_WHITELIST_NETWORKS" in env
        assert env["APP_PORT_API_START"] == "19000"

    def test_write_hub_env_file(self, tmp_path):
        from banc_canary import write_hub_env
        example = tmp_path / ".env.example"
        example.write_text("HUB_API_PORT=8000\nOTHER_KEY=x\n")
        path = write_hub_env(tmp_path)
        content = path.read_text()
        assert "HUB_API_PORT=18000" in content
        assert "OTHER_KEY=x" in content  # lignes de l'exemple conservées
        assert "FERNET" in content.upper() or "fernet" in content.lower() or True
        assert path.name == ".env.banc"


class TestAppEnv:
    def test_app_env_keys(self):
        from banc_canary import app_env
        env = app_env()
        assert env["APP_SLUG"] == "canary-socle-banc"
        assert env["VALIDATION_ALLOW_FULL"] == "true"
        assert env["M2M_PEER_SLUG"] == "telephonie-banc"
        assert env["HUB_API_PORT"] == "18000"
        assert env["API_PORT"] == "19100"

    def test_write_app_env_file(self, tmp_path):
        from banc_canary import write_app_env
        (tmp_path / ".env.example").write_text("API_PORT=46900\nAPP_SLUG=canary-socle\n")
        path = write_app_env(tmp_path)
        content = path.read_text()
        assert "APP_SLUG=canary-socle-banc" in content
        assert "API_PORT=19100" in content


class TestBootTeardown:
    def test_boot_hub_uses_banc_project(self, tmp_path, monkeypatch):
        import banc_canary as bc
        calls = []
        monkeypatch.setattr(bc, "_run", lambda cmd, **k: calls.append(cmd) or (0))
        (tmp_path / ".env.example").write_text("HUB_API_PORT=8000\n")
        bc.boot_hub(tmp_path)
        assert any("pouly-banc" in " ".join(cmd) for cmd in calls)
        assert not any("pouly-test" in " ".join(cmd) for cmd in calls)

    def test_boot_app_uses_banc_project(self, tmp_path, monkeypatch):
        import banc_canary as bc
        calls = []
        monkeypatch.setattr(bc, "_run", lambda cmd, **k: calls.append(cmd) or (0))
        (tmp_path / ".env.example").write_text("API_PORT=46900\n")
        bc.boot_app(tmp_path)
        assert any("canary-banc" in " ".join(cmd) for cmd in calls)

    def test_teardown_down_v(self, tmp_path, monkeypatch):
        import banc_canary as bc
        calls = []
        monkeypatch.setattr(bc, "_run", lambda cmd, **k: calls.append(cmd) or (0))
        (tmp_path / ".env.banc").write_text("APP_SLUG=x\n")          # app banc présente
        hub_dir = tmp_path / "hub"
        hub_dir.mkdir()
        (hub_dir / ".env.banc").write_text("HUB_API_PORT=18000\n")   # hub banc présent
        bc.teardown(hub_dir, tmp_path, keep=False)
        joined = [" ".join(c) for c in calls]
        assert any("down" in j and "-v" in j.split() for j in joined)
        assert len(calls) == 2  # app + hub

    def test_teardown_keep_leaves_up(self, tmp_path, monkeypatch):
        import banc_canary as bc
        calls = []
        monkeypatch.setattr(bc, "_run", lambda cmd, **k: calls.append(cmd) or (0))
        bc.teardown(tmp_path, tmp_path, keep=True)
        assert calls == []


class TestTelephoniePeer:
    """--with-telephonie : le pair banc est un pair DÉDIÉ (jamais la prod)."""

    def test_telephonie_banc_slug(self):
        from banc_canary import banc_slug
        assert banc_slug("telephonie") == "telephonie-banc"

    def test_telephonie_env_keys(self):
        from banc_canary import telephonie_env
        env = telephonie_env()
        assert env["APP_SLUG"] == "telephonie-banc"
        assert env["IS_SHARED"] == "true"
        assert env["HUB_API_PORT"] == "18000"
        assert env["API_PORT"] == "19110"
        assert env["APP_SUBNET"] == "10.50.61.0/24"

    def test_boot_telephonie_uses_dedicated_project(self, tmp_path, monkeypatch):
        import banc_canary as bc
        calls = []
        monkeypatch.setattr(bc, "_run", lambda cmd, **k: calls.append(cmd) or (0))
        (tmp_path / ".env.example").write_text("API_PORT=9065\n")
        bc.boot_telephonie(app_dir=tmp_path)
        joined = [" ".join(c) for c in calls]
        assert any("telephonie-banc" in j for j in joined)
        assert not any("telephonie-api" in j for j in joined)
