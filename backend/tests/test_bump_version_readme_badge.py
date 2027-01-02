# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""
Le badge de version du README.md suit le fichier VERSION.

Release 2.46.0 publiée avec un badge README resté à une version antérieure :
`scripts/bump_version.py` synchronisait docs/API.md mais pas README.md. Ces
tests verrouillent la synchronisation (`update_readme_badge`, appelée par
`sync_all`) et la détection de dérive (`check_version_consistency`, appelée
par `bump_version.py --check`).

Sans conftest ni dépendance au socle : le script est stdlib-only, le test
tourne donc dans le job CI du gabarit (`pytest --noconftest`).
"""
import importlib.util
import re
import sys
from pathlib import Path

import pytest

# Local : <repo>/scripts ; conteneur : /app/scripts (COPY scripts/ de l'image
# api, Dockerfile.backend). parents[2] vaut / dans le conteneur (backend/ est
# copié à plat dans /app) : on sonde les deux layouts. Skip défensif si le
# script est réellement indisponible — jamais de faux pass.
_HERE = Path(__file__).resolve()
_SCRIPT = None
for _candidate in (_HERE.parents[2] / "scripts", _HERE.parents[1] / "scripts"):
    if (_candidate / "bump_version.py").is_file():
        _SCRIPT = _candidate / "bump_version.py"
        break
if _SCRIPT is None:
    pytest.skip(
        "layout repo absent du conteneur : scripts/bump_version.py indisponible",
        allow_module_level=True,
    )

_spec = importlib.util.spec_from_file_location("bump_version_under_test", _SCRIPT)
_bv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _bv
_spec.loader.exec_module(_bv)

BADGE = "![version](https://img.shields.io/badge/version-{v}-blue)"


def _make_repo(tmp_path: Path, readme: str) -> None:
    """Dépôt minimal : VERSION + CHANGELOG (exigés par --check) + README."""
    (tmp_path / "VERSION").write_text("9.9.9\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("## [9.9.9] - 1 janvier 2027\n\n- x\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    # Le script lit ROOT_DIR/VERSION_FILE comme globals de module : on pointe
    # les deux sur le dépôt temporaire (VERSION_FILE est figé à l'import).
    _bv.ROOT_DIR = tmp_path
    _bv.VERSION_FILE = tmp_path / "VERSION"


def test_update_readme_badge_remplace_le_badge_perime(tmp_path):
    _make_repo(tmp_path, f"# Titre\n\n{BADGE.format(v='1.0.0')}\n\nTexte.\n")
    assert _bv.update_readme_badge("9.9.9") is True
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert BADGE.format(v="9.9.9") in readme
    assert BADGE.format(v="1.0.0") not in readme


def test_update_readme_badge_insere_apres_le_titre_si_absent(tmp_path):
    _make_repo(tmp_path, "# Titre\n\nTexte.\n")
    assert _bv.update_readme_badge("9.9.9") is True
    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    lines = readme.split("\n")
    assert BADGE.format(v="9.9.9") in readme
    assert lines[0] == "# Titre"
    assert BADGE.format(v="9.9.9") == lines[2]  # titre, ligne vide, badge


def test_check_version_consistency_detecte_le_badge_en_retard(tmp_path):
    _make_repo(tmp_path, f"# Titre\n\n{BADGE.format(v='1.0.0')}\n\nTexte.\n")
    ok = _bv.check_version_consistency()
    assert ok is False, "--check doit échouer quand le badge README est en retard"


def test_check_version_consistency_vert_avec_badge_a_jour(tmp_path):
    _make_repo(tmp_path, f"# Titre\n\n{BADGE.format(v='9.9.9')}\n\nTexte.\n")
    ok = _bv.check_version_consistency()
    assert ok is True, "--check doit passer quand le badge README suit VERSION"
