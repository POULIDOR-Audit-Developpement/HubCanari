# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""Pin `APP_TEMPLATE_VERSION` : chaque app sait quel gabarit l'a produite.

Écrit par INITIALISE dans `.env.example` et `.env` (valeur = VERSION du gabarit au moment
de la génération). `scripts/bump_version.py` ne le resynchronise que dans le gabarit
(détecté par `scripts/build_manifest.py`, GABARIT_ONLY — jamais `ACTIONS/PYTHON/INITIALISE.py`,
reliquat pré-R1 que portent 28 apps du parc) : dans une app, un bump ne doit JAMAIS le
bouger (Review Focus 4 du plan R2).

Sans conftest ni dépendance au socle : `bump_version.py` est stdlib-only, le test tourne
donc aussi dans le job CI du gabarit (`pytest --noconftest`).
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts/bump_version.py").is_file(),
    reason="conteneur api",
)

ENV_FILES = (".env.example", ".env")


def _seed(tmp_path, gabarit: bool):
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend/package.json").write_text('{"name":"x","version":"1.0.0"}')
    (tmp_path / ".env.example").write_text("APP_VERSION=1.0.0\nAPP_TEMPLATE_VERSION=1.0.0\n")
    (tmp_path / ".env").write_text("APP_VERSION=1.0.0\nAPP_TEMPLATE_VERSION=1.0.0\n")
    if gabarit:
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts/build_manifest.py").write_text("# gabarit seulement\n")


def _bump(tmp_path):
    spec = importlib.util.spec_from_file_location("bv", ROOT / "scripts/bump_version.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.ROOT_DIR = tmp_path
    mod.VERSION_FILE = tmp_path / "VERSION"
    return mod


def _pin(path: Path) -> str:
    m = re.search(r"^APP_TEMPLATE_VERSION=(.*)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return m.group(1).strip() if m else "<absent>"


def test_bump_updates_template_pin_in_gabarit(tmp_path):
    _seed(tmp_path, gabarit=True)
    mod = _bump(tmp_path)
    mod.sync_all("1.1.0")
    assert _pin(tmp_path / ".env.example") == "1.1.0"
    assert _pin(tmp_path / ".env") == "1.1.0"


def test_bump_keeps_template_pin_in_an_app(tmp_path):
    """Review Focus 4 : le pin d'une app ne suit jamais VERSION de l'app au bump."""
    _seed(tmp_path, gabarit=False)
    mod = _bump(tmp_path)
    assert mod.update_template_pin("1.1.0") is False
    mod.sync_all("1.1.0")
    assert _pin(tmp_path / ".env.example") == "1.0.0"
    assert _pin(tmp_path / ".env") == "1.0.0"
    assert 'APP_VERSION=1.1.0' in (tmp_path / ".env.example").read_text(encoding="utf-8")


def test_bump_keeps_template_pin_in_an_app_carrying_the_initialise_py_relic(tmp_path):
    """C1 (relecture R3) : 28 apps du parc portent encore `ACTIONS/PYTHON/INITIALISE.py`.
    Pris pour « c'est le gabarit », un bump y écrasait le pin par la version de l'app."""
    _seed(tmp_path, gabarit=False)
    (tmp_path / "ACTIONS/PYTHON").mkdir(parents=True)
    (tmp_path / "ACTIONS/PYTHON/INITIALISE.py").write_text("# reliquat pré-R1\n")
    (tmp_path / "VERSION").write_text("1.1.0\n")
    (tmp_path / "CHANGELOG.md").write_text("# Journal\n\n## [1.1.0] - 1 janvier 2027\n")
    mod = _bump(tmp_path)
    assert mod._is_gabarit() is False
    assert mod.update_template_pin("1.1.0") is False                    # inerte
    mod.sync_all("1.1.0")
    assert _pin(tmp_path / ".env.example") == "1.0.0"
    assert _pin(tmp_path / ".env") == "1.0.0"
    assert mod.check_version_consistency() is True                      # aucun rapprochement pin/VERSION dans une app


def test_update_template_pin_never_inserts_a_missing_line(tmp_path):
    """La clé est portée par le `.env.example` du gabarit : le bump la resynchronise,
    il ne l'invente pas dans un fichier qui ne la déclare pas."""
    _seed(tmp_path, gabarit=True)
    (tmp_path / ".env.example").write_text("APP_VERSION=1.0.0\n")
    mod = _bump(tmp_path)
    assert mod.update_template_pin("1.1.0") is True
    assert (tmp_path / ".env.example").read_text(encoding="utf-8") == "APP_VERSION=1.0.0\n"
    assert _pin(tmp_path / ".env") == "1.1.0"


def test_check_flags_stale_pin_in_gabarit_only(tmp_path):
    """`--check` : pin ≠ VERSION est une incohérence dans le gabarit, jamais dans une app
    (dans une app, VERSION est celle de l'app, le pin celle du gabarit qui l'a générée)."""
    for gabarit in (True, False):
        shelf = tmp_path / ("gabarit" if gabarit else "app")
        shelf.mkdir()
        _seed(shelf, gabarit=gabarit)
        (shelf / "VERSION").write_text("1.1.0\n")
        (shelf / "CHANGELOG.md").write_text("# Journal\n\n## [1.1.0] - 1 janvier 2027\n")
        (shelf / ".env.example").write_text("APP_VERSION=1.1.0\nAPP_TEMPLATE_VERSION=1.0.0\n")
        (shelf / "frontend/package.json").write_text('{"name":"x","version":"1.1.0"}')
        mod = _bump(shelf)
        if gabarit:
            assert mod.check_version_consistency() is False, "pin périmé non signalé dans le gabarit"
            assert mod.update_template_pin("1.1.0") is True
            assert _pin(shelf / ".env.example") == "1.1.0"
        assert mod.check_version_consistency() is True


def test_env_example_declares_template_pin():
    if not (ROOT / "scripts/build_manifest.py").is_file():
        pytest.skip("assertion du gabarit seulement : dans une app, VERSION ≠ pin de gabarit")
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    m = re.search(r"^APP_TEMPLATE_VERSION=(.+)$", text, re.MULTILINE)
    assert m, "APP_TEMPLATE_VERSION absent du .env.example du gabarit"
    assert m.group(1).strip() == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    keys = [line.split("=", 1)[0] for line in text.splitlines()]
    assert keys.index("APP_SOCLE_VERSION") < keys.index("APP_TEMPLATE_VERSION") < keys.index("API_PORT"), (
        "APP_TEMPLATE_VERSION se déclare après APP_SOCLE_VERSION"
    )


# --- INITIALISE écrit le pin dans l'app générée --------------------------------

ENV_EXAMPLE = (
    "APP_SLUG=mon-app\n"
    "APP_NAME=Mon Application\n"
    "APP_KIND=business\n"
    "APP_SOCLE_VERSION=2.52.0\n"
    "APP_TEMPLATE_VERSION=0.0.0\n"
    "APP_VERSION=2.47.2\n"
)

CONFIG = {
    "APP_SLUG": "exemple-app", "APP_NAME": "Exemple App", "APP_KIND": "business",
    "APP_DESCRIPTION": "Description", "HUB_HOST": "192.0.2.11", "HUB_API_PORT": "8000",
    "HUB_FRONTEND_PORT": "80", "API_PORT": "9020", "FRONTEND_PORT": "4260",
}


def _load_initialise():
    if not (ROOT / "scripts/build_manifest.py").is_file():
        pytest.skip("gabarit seul (scripts/build_manifest.py) : INITIALISE.py n'est pas un marqueur — "
                    "28 apps du parc en portent le reliquat")
    spec = importlib.util.spec_from_file_location(
        "gabarit_initialise_pin", ROOT / "ACTIONS/PYTHON/INITIALISE.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_initialise_writes_template_pin_from_gabarit_version(tmp_path):
    """`.env.example` et `.env` de l'app générée portent APP_TEMPLATE_VERSION = VERSION du
    gabarit copié (lue avant sa réinitialisation en 0.0.1 par le scaffold)."""
    mod = _load_initialise()
    (tmp_path / "VERSION").write_text("9.9.9\n", encoding="utf-8")
    for writer, filename in ((mod.update_env_example, ".env.example"), (mod.create_env_file, ".env")):
        (tmp_path / ".env.example").write_text(ENV_EXAMPLE, encoding="utf-8")
        assert writer(tmp_path, CONFIG) is True
        assert _pin(tmp_path / filename) == "9.9.9", f"{filename} : pin du gabarit non écrit"
    # Le pin ne suit pas APP_VERSION de l'app (0.0.1) : VERSION reste la source du pin.
    assert 'APP_VERSION=0.0.1' in (tmp_path / ".env").read_text(encoding="utf-8")
