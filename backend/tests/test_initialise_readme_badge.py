# SPDX-License-Identifier: MIT
"""INITIALISE : le README généré porte le badge de version.

`scripts/bump_version.py --check` exige un badge `![version](…version-X.Y.Z-blue)`
en tête du README ; sans lui, toute app fraîchement générée échoue au contrôle
de cohérence de version (constaté par le portail de preuve `template_e2e.sh`).
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INITIALISE = ROOT / "ACTIONS/PYTHON/INITIALISE.py"
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts/build_manifest.py").is_file(),
    reason="scripts/build_manifest.py absent : gabarit seulement (INITIALISE.py subsiste dans les apps héritées)"
)

BADGE = "![version](https://img.shields.io/badge/version-0.0.1-blue)"


def _load():
    spec = importlib.util.spec_from_file_location("gabarit_initialise", INITIALISE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_create_readme_emits_version_badge_after_title(tmp_path):
    mod = _load()
    config = {
        "APP_KIND": mod.APP_KIND_BUSINESS,
        "APP_NAME": "Exemple App",
        "APP_SLUG": "exemple-app",
        "APP_DESCRIPTION": "Application d'exemple",
        "API_PORT": "9045",
        "FRONTEND_PORT": "4250",
        "HUB_HOST": "192.0.2.10",
    }
    assert mod.create_readme(tmp_path, config) is True
    lines = (tmp_path / "README.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Exemple App"
    assert lines[2] == BADGE
    # le motif exact attendu par scripts/bump_version.py (update_readme_badge / --check)
    pattern = r"(!\[version\]\(https://img\.shields\.io/badge/version-)[\d]+\.[\d]+\.[\d]+(-blue\))"
    assert re.search(pattern, "\n".join(lines))


def test_create_readme_announces_pinned_socle_in_header(tmp_path):
    """`test_socle_alignement` exige « (socle X.Y.Z) » en tête du README, égal au pin
    `APP_SOCLE_VERSION` de `.env.example` : le README généré doit l'annoncer, sinon
    cette garde est rouge dans toute app fraîchement générée."""
    mod = _load()
    (tmp_path / ".env.example").write_text(
        "APP_SOCLE_VERSION=2.52.0\nAPP_TEMPLATE_VERSION=2.48.0\n", encoding="utf-8")
    config = {
        "APP_KIND": mod.APP_KIND_BUSINESS, "APP_NAME": "Exemple App", "APP_SLUG": "exemple-app",
        "APP_DESCRIPTION": "Application d'exemple", "API_PORT": "9045",
        "FRONTEND_PORT": "4250", "HUB_HOST": "192.0.2.10",
    }
    assert mod.create_readme(tmp_path, config) is True
    head = (tmp_path / "README.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
    assert re.search(r"\(socle 2\.52\.0\)", head)
    assert "2.48.0" in head                     # gabarit d'origine, lui aussi annoncé
