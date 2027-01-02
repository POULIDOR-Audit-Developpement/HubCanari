# SPDX-License-Identifier: MIT
"""INITIALISE : le lockfile front porte la même identité que package.json.

`update_frontend_package_json` écrit `name`/`version` dans `frontend/package.json`
à la création ; sans miroir dans `frontend/package-lock.json`, la garde
`test_frontend_lock_sync.py` (livrée à toute app) est rouge dans chaque app
fraîchement générée.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INITIALISE = ROOT / "ACTIONS/PYTHON/INITIALISE.py"
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts/build_manifest.py").is_file(),
    reason="scripts/build_manifest.py absent : gabarit seulement (INITIALISE.py subsiste dans les apps héritées)"
)


def _load():
    spec = importlib.util.spec_from_file_location("gabarit_initialise", INITIALISE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed(tmp_path: Path) -> None:
    fe = tmp_path / "frontend"
    fe.mkdir()
    (fe / "package.json").write_text(json.dumps({"name": "x", "version": "9.9.9"}))
    (fe / "package-lock.json").write_text(
        json.dumps(
            {
                "name": "hubapp-frontend",
                "version": "2.46.10",
                "lockfileVersion": 3,
                "packages": {
                    "": {"name": "hubapp-frontend", "version": "2.46.10", "dependencies": {}}
                },
            }
        )
    )


def test_sync_frontend_lock_identity_mirrors_package_json(tmp_path):
    mod = _load()
    _seed(tmp_path)
    assert mod.update_frontend_package_json(tmp_path, {"APP_SLUG": "exemple-app"}) is True
    assert mod.sync_frontend_lock_identity(tmp_path) is True
    lock = json.loads((tmp_path / "frontend/package-lock.json").read_text())
    assert (lock["name"], lock["version"]) == ("exemple-app-frontend", "0.0.1")
    root_pkg = lock["packages"][""]
    assert (root_pkg["name"], root_pkg["version"]) == ("exemple-app-frontend", "0.0.1")
    assert lock["lockfileVersion"] == 3  # le reste du lock est intact


def test_sync_frontend_lock_identity_is_noop_when_in_phase(tmp_path):
    """True = étape OK (convention des autres étapes d'INITIALISE), même sans modif."""
    mod = _load()
    _seed(tmp_path)
    mod.update_frontend_package_json(tmp_path, {"APP_SLUG": "exemple-app"})
    mod.sync_frontend_lock_identity(tmp_path)
    assert mod.sync_frontend_lock_identity(tmp_path) is True


def test_sync_frontend_lock_identity_tolerates_missing_lock(tmp_path):
    """Pas de lockfile (variante de gabarit) : l'étape réussit, elle n'échoue pas."""
    mod = _load()
    _seed(tmp_path)
    (tmp_path / "frontend/package-lock.json").unlink()
    assert mod.sync_frontend_lock_identity(tmp_path) is True
