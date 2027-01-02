# SPDX-License-Identifier: MIT
"""`bump_version.py` : la version va aussi dans `frontend/package-lock.json`.

La garde `test_frontend_lock_sync.py` est livrée à toute app ; si le bump
n'écrit que `package.json`, elle devient rouge au premier `make bump-*` — en
 commençant par la release qui l'introduit.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/bump_version.py"
pytestmark = pytest.mark.skipif(
    not SCRIPT.is_file(), reason="scripts/bump_version.py absent (conteneur api)"
)


def _load():
    spec = importlib.util.spec_from_file_location("gabarit_bump_version", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed(root: Path, with_lock: bool = True) -> None:
    fe = root / "frontend"
    fe.mkdir(parents=True)
    pkg = {"name": "app-frontend", "version": "1.2.3"}
    (fe / "package.json").write_text(json.dumps(pkg))
    if with_lock:
        lock = {"name": "app-frontend", "version": "1.2.3", "lockfileVersion": 3,
                "packages": {"": dict(pkg)}}
        (fe / "package-lock.json").write_text(json.dumps(lock))


def test_bump_package_json_mirrors_version_into_lockfile(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "ROOT_DIR", tmp_path)
    _seed(tmp_path)
    assert mod.update_package_json("1.3.0") is True
    lock = json.loads((tmp_path / "frontend/package-lock.json").read_text())
    assert lock["version"] == "1.3.0"
    assert lock["packages"][""]["version"] == "1.3.0"
    # le reste du lock est intact
    assert lock["name"] == "app-frontend" and lock["packages"][""]["name"] == "app-frontend"
    assert lock["lockfileVersion"] == 3


def test_bump_package_json_without_lockfile_still_succeeds(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "ROOT_DIR", tmp_path)
    _seed(tmp_path, with_lock=False)
    assert mod.update_package_json("1.3.0") is True
    assert not (tmp_path / "frontend/package-lock.json").exists()
