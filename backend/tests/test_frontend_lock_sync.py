# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""Garde statique : `frontend/package-lock.json` est en phase avec `package.json`.

Le lock est mis en phase par `scripts/bump_version.py` à chaque bump (miroir de
la version dans le lock) et par INITIALISE à la création (miroir de l'identité),
jamais édité à la main : il doit porter le même `name`/`version` que `package.json`
(il était resté en
2.46.0 contre un `package.json` en 2.46.10). Un lock qui dérive n'est plus une
réponse fiable à « quelles versions ce gabarit livre-t-il ? ».
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "frontend/package-lock.json"
pytestmark = pytest.mark.skipif(
    not LOCK.is_file(),
    reason="frontend/package-lock.json absent de cet hôte (conteneur api) — garde du dépôt non applicable",
)

def test_lockfile_name_and_version_match_package_json():
    pkg = json.loads((ROOT / "frontend/package.json").read_text())
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    root_pkg = lock["packages"][""]
    assert root_pkg["name"] == pkg["name"]
    assert root_pkg["version"] == pkg["version"]
