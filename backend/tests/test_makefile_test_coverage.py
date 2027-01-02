# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""`make test` doit couvrir TOUT l'outillage du gabarit, pas seulement backend/tests.

Jusqu'à la 2.46.10, la suite `ACTIONS/PYTHON`, les tests des scripts et le
harnois bash de `mcp-hub.sh` étaient verts mais branchés nulle part (ni
`make test`, ni la CI) — cf. spec « copies pures » §1.3. Lecture de texte
brute du Makefile : aucun make ni docker requis, tourne aussi en CI sans le socle.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAKEFILE = ROOT / "Makefile"

# Conteneur (/app/tests/) : seul backend/ est copié dans l'image — pas de Makefile,
# cette garde du dépôt ne s'y applique pas (même convention que test_makefile_compose_env).
pytestmark = pytest.mark.skipif(
    not MAKEFILE.is_file(),
    reason="Makefile absent de cet hôte (conteneur api) — garde du dépôt non applicable",
)

def _recipe(target: str) -> str:
    text = MAKEFILE.read_text()
    m = re.search(rf"^{re.escape(target)}:.*?\n((?:\t.*\n)+)", text, re.M)
    assert m, f"cible {target} introuvable"
    return m.group(1)

def test_make_test_delegates_to_test_outillage():
    recipe = _recipe("test")
    assert "$(MAKE) test-outillage" in recipe, (
        "make test doit appeler make test-outillage (source unique de la suite d'outillage)")


def test_test_outillage_runs_actions_scripts_and_harness():
    recipe = _recipe("test-outillage")
    for needle in ("ACTIONS/PYTHON", "scripts/test_update_env.py",
                   "scripts/test_set_app_subnet.py", "tests/test_mcp_hub_wrapper.sh",
                   "HUB_MCP_TEST_MODE=1"):
        assert needle in recipe, f"make test-outillage n'exécute pas : {needle}"


def _phony_targets() -> set[str]:
    """Cibles déclarées `.PHONY` (déclaration sur une ou plusieurs lignes)."""
    m = re.search(r"^\.PHONY:((?:[^\n]*\\\n)*[^\n]*)$", MAKEFILE.read_text(), re.M)
    assert m, "aucune déclaration .PHONY dans le Makefile"
    return set(m.group(1).replace("\\", " ").split())


def test_makefile_includes_app_mk():
    """Les cibles propres à une app vivent dans `app.mk` (spécificités d'app, spec
    « copies pures » §6.4) : le Makefile livré reste byte-identique d'une app à
    l'autre — il se termine par `-include app.mk` (facultatif : `-include`, aucune
    erreur quand l'app n'en a pas)."""
    assert MAKEFILE.read_text().rstrip().endswith("-include app.mk")


def test_manifest_targets_call_build_manifest():
    """`make manifest` régénère template-manifest.yaml, `make manifest-check` le
    vérifie (CI) : un seul outil, scripts/build_manifest.py (GABARIT_ONLY — absent
    d'une app générée, la CI le saute là-bas)."""
    assert "python3 scripts/build_manifest.py" in _recipe("manifest")
    assert "python3 scripts/build_manifest.py --check" in _recipe("manifest-check")


def test_tooling_targets_are_phony():
    """Sans .PHONY, un fichier `manifest` ou `print-compose` posé dans l'app ferait
    passer la cible pour à jour (recette jamais jouée)."""
    assert {"manifest", "manifest-check", "print-compose"} <= _phony_targets(), _phony_targets()


def test_bump_targets_refresh_manifest_only_in_gabarit():
    """Un bump change VERSION : le manifeste porte `version` et des hashes — sans
    rafraîchissement, `make manifest-check` (CI) est rouge à chaque release. Le Makefile
    est livré aux apps, où scripts/build_manifest.py n'existe pas : garde obligatoire."""
    for target in ("bump-patch", "bump-minor", "bump-major"):
        recipe = _recipe(target)
        assert "manifest" in recipe, f"{target} ne rafraîchit pas le manifeste"
        assert "scripts/build_manifest.py" in recipe, f"{target} : rafraîchissement non gardé (apps)"


def test_manifest_targets_are_inert_in_apps():
    for target in ("manifest", "manifest-check"):
        assert "scripts/build_manifest.py" in _recipe(target), f"{target} : garde absente (apps)"


def test_makefile_exposes_sync_template_targets():
    """`make sync-template` (état, lecture seule) puis `make sync-template-apply`
    (application sûre) : une app se met à niveau du gabarit en deux commandes,
    plus de migration manuelle fichier par fichier (spec « copies pures » §7.1).
    L'outil `scripts/sync_template.py` est livré aux apps (COPY) ; le gabarit du
    parc lui est transmis par `HUBTEMPLATE_DIR` (sinon détecté en remontant)."""
    text = MAKEFILE.read_text()
    assert "HUBTEMPLATE_DIR ?=" in text
    check, apply_ = _recipe("sync-template"), _recipe("sync-template-apply")
    assert "scripts/sync_template.py" in check and "--apply" not in check
    assert "--apply" in apply_
    assert "HUBTEMPLATE_DIR" in check                      # la variable est transmise à l'outil
    # e3 (relecture R3) : entre guillemets — un chemin du gabarit avec une espace ne coupe
    # pas la valeur en deux mots pour le shell.
    for recipe in (check, apply_):
        assert 'HUBTEMPLATE_DIR="$(HUBTEMPLATE_DIR)"' in recipe, recipe
    assert {"sync-template", "sync-template-apply"} <= _phony_targets(), _phony_targets()


def test_skills_and_ds_targets_refresh_manifest_in_gabarit():
    """Les chemins managed_by sont hashés : sans rafraîchissement, make sync-skills ou
    update-ds laissent manifest-check rouge jusqu'à un make manifest manuel."""
    for target in ("sync-skills", "update-ds"):
        recipe = _recipe(target)
        assert "manifest" in recipe and "scripts/build_manifest.py" in recipe, target
        # En FIN de recette : le manifeste est resynchronisé une fois les fichiers posés.
        last = recipe.rstrip("\n").splitlines()[-1]
        assert "scripts/build_manifest.py" in last and "manifest" in last, (target, last)


def test_manifest_targets_have_a_real_guard_in_apps():
    """Le Makefile est livré aux apps, où scripts/build_manifest.py n'existe pas :
    `make manifest` / `make manifest-check` doivent y être inertes (exit 0, message),
    pas « can't open file » (constaté dans horaires adoptée — le test R2 ne vérifiait
    que la présence du chemin dans la recette, pas la garde)."""
    for target in ("manifest", "manifest-check"):
        recipe = _recipe(target)
        assert "[ -f scripts/build_manifest.py ]" in recipe, f"{target} : garde [ -f ] absente"
