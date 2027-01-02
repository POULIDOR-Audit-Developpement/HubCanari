# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""INITIALISE ne cuit plus l'identité dans l'outillage (gabarit R2, « copies pures »).

Avant : `update_docker_compose`, `update_dockerfile_frontend`, `update_frontend_index`
et `update_backend_tests_identity` substituaient slug, nom et ports dans des fichiers
d'outillage → chaque app divergeait du gabarit dès sa création, et `backend/tests` livré
portait l'identité en dur.

Désormais ces fichiers sont livrés tels quels (défauts neutres, identité lue dans `.env`
à l'exécution). L'identité ne vit que dans `.env` / `.env.example` (`APP_SLUG`, `APP_NAME`,
`APP_KIND`), `hub-app.yaml` et `frontend/package.json`.
"""
import importlib.util
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# INITIALISE.py est absent de l'image api et de toute app générée
# (auto-supprimé en fin de scaffold) : test repo-only.
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts/build_manifest.py").is_file(),
    reason="scripts/build_manifest.py absent : gabarit seulement (INITIALISE.py subsiste dans les apps héritées)",
)


def load_initialise():
    """Charge INITIALISE.py par chemin (il n'est pas importable en module)."""
    spec = importlib.util.spec_from_file_location(
        "gabarit_initialise", ROOT / "ACTIONS/PYTHON/INITIALISE.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Outillage livré tel quel : byte-identique au gabarit dans toute app générée.
OUTILLAGE = ["docker-compose.yml", "Dockerfile.frontend", "frontend/index.html"]

# Identité ≠ défauts du gabarit sur chaque axe (slug, nom, Hub, ports) : toute
# substitution restante se verrait dans les octets.
CONFIG = {
    "APP_SLUG": "exemple-app",
    "APP_NAME": "Exemple App",
    "APP_DESCRIPTION": "Description de l'application d'exemple",
    "HUB_HOST": "192.0.2.10",
    "HUB_API_PORT": "8001",
    "HUB_FRONTEND_PORT": "81",
    "API_PORT": "9020",
    "FRONTEND_PORT": "4260",
    "APP_KIND": "business",
}


def _seed(root: Path) -> None:
    for rel in OUTILLAGE:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((ROOT / rel).read_bytes())


def _assert_outillage_untouched(root: Path) -> None:
    for rel in OUTILLAGE:
        assert (root / rel).read_bytes() == (ROOT / rel).read_bytes(), f"{rel} : identité cuite"


def test_identity_steps_leave_outillage_untouched(tmp_path):
    """Les étapes d'identité ne touchent plus l'outillage : les défauts neutres du
    gabarit restent, `.env` porte l'identité."""
    mod = load_initialise()
    _seed(tmp_path)
    assert mod.update_docker_compose(tmp_path, CONFIG) is True
    _assert_outillage_untouched(tmp_path)


def test_identity_substitution_functions_are_gone():
    mod = load_initialise()
    for name in ("update_backend_tests_identity", "update_dockerfile_frontend", "update_frontend_index"):
        assert not hasattr(mod, name), f"{name} subsiste : l'outillage doit être livré tel quel"


def test_no_identity_step_writes_the_outillage(tmp_path):
    """Toutes les étapes d'identité conservées (.env, .env.example, package.json,
    certificat Hub) laissent l'outillage — conftest de `backend/tests` compris — intact."""
    mod = load_initialise()
    _seed(tmp_path)
    for rel in (".env.example", "frontend/package.json", "hub-app.yaml", "backend/tests/conftest.py"):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, dst)
    before = {rel: (tmp_path / rel).read_bytes()
              for rel in OUTILLAGE + ["backend/tests/conftest.py"]}
    (tmp_path / "VERSION").write_text("9.9.9\n", encoding="utf-8")

    assert mod.create_env_file(tmp_path, CONFIG) is True
    assert mod.update_env_example(tmp_path, CONFIG) is True
    assert mod.update_docker_compose(tmp_path, CONFIG) is True
    assert mod.update_frontend_package_json(tmp_path, CONFIG) is True
    assert mod.sync_frontend_lock_identity(tmp_path) is True
    assert mod.update_hub_app_manifest(tmp_path, CONFIG) is True

    for rel, content in before.items():
        assert (tmp_path / rel).read_bytes() == content, f"{rel} : identité cuite"
    # L'identité a bien été écrite — dans les fichiers d'identité, eux.
    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "APP_SLUG=exemple-app" in env and "APP_NAME=Exemple App" in env
    assert "slug: exemple-app" in (tmp_path / "hub-app.yaml").read_text(encoding="utf-8")


ENV_EXAMPLE = (
    "# Configuration de l'application Template Hub\n"
    "APP_SLUG=mon-app\n"
    "APP_NAME=Mon Application\n"
    "APP_KIND=business\n"
    "APP_DESCRIPTION=Application template avec authentification Hub\n"
)


def _app_kind(text: str) -> str:
    m = re.search(r"^APP_KIND=(.*)$", text, re.MULTILINE)
    assert m, "APP_KIND absent du fichier d'environnement"
    return m.group(1).strip()


@pytest.mark.parametrize("kind", ["business", "client", "other", "tool"])
def test_env_files_carry_certified_type(tmp_path, kind):
    """`.env.example` et `.env` portent `APP_KIND` = type du certificat Hub (`spec.type`).

    Les tests backend générés attendent ce type (conftest : `APP_KIND` de l'env) : il doit
    être identique à ce que `update_hub_app_manifest` écrit — `tool` pour une app outil,
    `business` pour tout autre type d'app (client, métier, autre).
    """
    mod = load_initialise()
    config = {**CONFIG, "APP_KIND": kind}
    shutil.copy(ROOT / "hub-app.yaml", tmp_path / "hub-app.yaml")
    assert mod.update_hub_app_manifest(tmp_path, config) is True
    certified = re.search(r"^\s*type:\s*(\S+)\s*$",
                          (tmp_path / "hub-app.yaml").read_text(encoding="utf-8"), re.MULTILINE)
    assert certified, "spec.type absent du certificat"
    assert certified.group(1) == ("tool" if kind == "tool" else "business")

    # Chaque écriture part du .env.example du gabarit (dans main, le .env est créé AVANT
    # la mise à jour de .env.example) : chacun doit porter APP_KIND de façon autonome.
    for writer, filename in ((mod.create_env_file, ".env"), (mod.update_env_example, ".env.example")):
        (tmp_path / ".env.example").write_text(ENV_EXAMPLE, encoding="utf-8")
        (tmp_path / ".env").unlink(missing_ok=True)
        assert writer(tmp_path, config) is True
        assert _app_kind((tmp_path / filename).read_text(encoding="utf-8")) == certified.group(1), (
            f"{filename} : APP_KIND ≠ type du certificat (kind={kind})"
        )
