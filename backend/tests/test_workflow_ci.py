# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""Le workflow CI (.github/workflows/test.yml) ne recopie plus ce qui vit ailleurs
(spec « copies pures » §5, « Pins en double », « Node », « Workflow valable pour
toute app »). Lecture de texte brute : aucune dépendance YAML, tourne aussi en CI
sans le socle. Un workflow YAML qui réintroduit un littéral ou une liste manuelle
rend ces gardes rouges avant que la CI ne tourne sur une copie dérivée.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/test.yml"

# Conteneur (/app/tests/) : seul backend/ est copié dans l'image — le workflow n'y
# est pas, ces gardes du dépôt ne s'appliquent pas (même convention que les
# gardes sœurs Makefile / Dockerfiles).
pytestmark = pytest.mark.skipif(
    not WORKFLOW.is_file(),
    reason="workflow absent de cet hôte (conteneur api) — garde du dépôt non applicable",
)
WF = WORKFLOW.read_text() if WORKFLOW.is_file() else ""

def test_workflow_has_no_manual_test_list():
    for forbidden in ("--noconftest", "--ignore=tests/", "--deselect"):
        assert forbidden not in WF, f"liste manuelle de tests dans la CI : {forbidden}"

def test_workflow_node_matches_dockerfile():
    wf_majors = {int(m) for m in re.findall(r"node-version:\s*['\"]?(\d+)", WF)}
    docker_major = int(re.search(r"FROM\s+node:(\d+)", (ROOT / "Dockerfile.frontend").read_text()).group(1))
    # Contrainte du plan R1 : AUCUN node-version codé en dur — la majeure est LUE
    # dans Dockerfile.frontend (étape → $GITHUB_ENV), la CI suit l'image par
    # construction. Un littéral, même aligné aujourd'hui, dérivera à la prochaine
    # montée de l'image.
    assert not wf_majors, (
        f"node-version codé en dur dans la CI : {sorted(wf_majors)} ; image node:{docker_major} — "
        "lire la majeure de Dockerfile.frontend dans $GITHUB_ENV")
    assert "Dockerfile.frontend" in WF, "la majeure Node doit être lue dans Dockerfile.frontend"

def test_workflow_has_no_duplicated_pins():
    assert not re.search(r"(fastapi|starlette|opentelemetry-api)==|eslint@", WF)

def test_workflow_runs_outillage_suite():
    assert "make test-outillage" in WF, (
        "la CI doit jouer la suite d'outillage du gabarit (ACTIONS, scripts, harnois) "
        "via make test-outillage — source unique partagée avec make test")


def test_workflow_reads_socle_from_public_channel_without_secret():
    """Le socle est lu depuis son dépôt public (canal stable) : aucun secret requis,
    et la CI prouve le gabarit contre le socle qu'une machine hors parc reçoit."""
    assert "repository: poulidor-hub/HUBsocle" in WF
    assert "secrets.HUBSOCLE_RO_TOKEN" not in WF
    assert "POULIDOR-Audit-Developpement/HUBsocle" not in WF


def test_workflow_is_valid_yaml():
    """Un `run:` nu contenant « : » casse le workflow (ScannerError) : jamais en CI."""
    import yaml
    doc = yaml.safe_load(WF)
    assert set(doc["jobs"]) == {"detect-nature", "pytest", "frontend-lint", "version-sync", "template-e2e"}


def test_checkout_paths_stay_under_workspace():
    """actions/checkout refuse un `path` hors de GITHUB_WORKSPACE (erreur runtime
    « Repository path … is not under … », constatée sur le runner) : tout checkout
    d'un autre dépôt vit sous `${{ github.workspace }}`, jamais sous runner.temp."""
    assert "${{ runner.temp }}" not in WF
    assert WF.count("path: ${{ github.workspace }}/HUBsocle") >= 2


def _pip_install(block: str) -> str | None:
    """Commande `pip install …` (lignes à continuation backslash), espaces normalisés."""
    m = re.search(r"pip install(?:[^\n]*\\\n)*[^\n]*", block)
    return " ".join(m.group(0).replace("\\\n", " ").split()) if m else None


def test_e2e_job_installs_the_same_test_stack_as_pytest_job():
    """L'e2e joue la suite backend COMPLÈTE de l'app générée (étape 5) : le job
    template-e2e doit installer exactement la stack de test du job pytest (pytest-asyncio
    pour les tests async, httpx, pyyaml, fastapi/starlette/otel pour les tests sans socle) —
    constaté sur runner : un paquet manquant = ImportError ou async non supporté."""
    pytest_job = WF[WF.index("  pytest:"):WF.index("  frontend-lint:")]
    e2e_job = WF[WF.index("  template-e2e:"):]
    assert _pip_install(pytest_job) is not None and _pip_install(e2e_job) is not None
    assert _pip_install(e2e_job) == _pip_install(pytest_job)
    assert "backend/pyproject.toml" in e2e_job, "le job template-e2e doit extraire le pyproject du socle (pins)"


def test_pins_are_read_by_a_single_script():
    """Un seul lecteur de pins pour tous les jobs : jamais de version littérale, jamais
    deux lecteurs inline qui divergent."""
    assert "tomllib.load(" not in WF, "lecteur de pins inline dans le workflow — utiliser scripts/read_socle_pins.py"
    assert WF.count("scripts/read_socle_pins.py") >= 2


def test_workflow_runs_manifest_check():
    assert "make manifest-check" in WF, (
        "la CI doit jouer make manifest-check (fichier suivi non classé, hash COPY périmé)")


def test_gabarit_only_ci_parts_are_conditional():
    """Le workflow est une COPIE livrée aux apps : `template-e2e` (INITIALISE.py absent
    d'une app générée) et `manifest-check` (build_manifest.py absent) ne tournent que dans
    le gabarit. Un `if: hashFiles(…)` AU NIVEAU DU JOB s'évalue avant tout checkout
    (workspace vide) : toujours faux, le job ne tourne jamais et le run reste vert
    avec un job sauté — la détection passe par un job dédié et sa sortie. Au niveau
    étape (après checkout), `hashFiles` est correct.

    La nature du dépôt se lit sur `scripts/build_manifest.py` (GABARIT_ONLY, jamais livré),
    JAMAIS sur `ACTIONS/PYTHON/INITIALISE.py` : 28 apps du parc portent encore ce reliquat
    pré-R1 — prises pour le gabarit, leur CI relancerait `template-e2e` sur le reliquat."""
    assert not re.search(r"^\s{4}if: hashFiles", WF, re.M), "if: hashFiles au niveau job — jamais vrai avant checkout"
    assert "detect-nature:" in WF
    assert "needs.detect-nature.outputs.gabarit == 'true'" in WF
    assert "hashFiles('scripts/build_manifest.py') != ''" in WF
    assert "sparse-checkout: scripts/build_manifest.py" in WF, "detect-nature doit extraire scripts/build_manifest.py"
    assert "[ -f scripts/build_manifest.py ]" in WF, "la nature se lit sur scripts/build_manifest.py"
    assert "-f ACTIONS/PYTHON/INITIALISE.py" not in WF, "INITIALISE.py n'est pas le marqueur du gabarit"
    assert "sparse-checkout: ACTIONS/PYTHON/INITIALISE.py" not in WF

def test_workflow_runs_template_e2e_script():
    assert "scripts/template_e2e.sh" in WF
    assert "template-e2e" in WF
