# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""`Dockerfile.backend` copie `VERSION` avec un mode lisible par tous.

Incident (31/12/2026, banc — montée en atelier de socle 2.54.9) : le socle lit
`/app/VERSION` à l'import (`hub_socle.config.get_app_version`). Or `COPY`
préserve le mode du fichier hôte : deux apps dont le `VERSION` était en `600`
(umask 077 d'une session — invisible pour git, qui ne suit que le bit exec)
ont produit une image `root:600` → `PermissionError` au démarrage → crash-loop
de l'api, détecté seulement parce que l'atelier a été monté avant la prod.

La garde exige `--chmod=644` sur la ligne `COPY … VERSION /app/VERSION` pour
que l'image soit immunisée au mode hôte, quel que soit l'umask de la session
qui a régénéré le fichier. Lecture de texte brute (parité
test_workflow_version_sync) : tourne aussi dans la suite CI sans le socle.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
DOCKERFILE = RACINE / "Dockerfile.backend"

# Conteneur (/app/tests/) : parents[2] vaut / — les Dockerfiles ne sont pas dans
# l'image (COPY backend/ /app/ copie backend/ à plat) → ignorés, comme les gardes
# sœurs (Makefile, scripts). Skip défensif : toute la classe lit ces fichiers.
pytestmark = pytest.mark.skipif(
    not (RACINE / "Dockerfile.backend").is_file() or not (RACINE / "Dockerfile.frontend").is_file(),
    reason="Dockerfiles absents de cet hôte (conteneur api) — garde du dépôt non applicable",
)


def _ligne_copy_version() -> str:
    """La ligne `COPY … VERSION /app/VERSION` du Dockerfile backend (brute)."""
    texte = DOCKERFILE.read_text(encoding="utf-8")
    lignes = [
        l.strip()
        for l in texte.splitlines()
        if re.match(r"^\s*COPY\b", l)
        and re.search(r"\bVERSION\s+/app/VERSION\s*$", l)
    ]
    assert lignes, f"aucune ligne `COPY … VERSION /app/VERSION` dans {DOCKERFILE.name}"
    return lignes[0]


class TestCopyVersionLisible:
    def test_copy_version_porte_chmod_644(self):
        """Sans `--chmod=644`, le mode hôte (600 possible) part dans l'image."""
        ligne = _ligne_copy_version()
        assert "--chmod=644" in ligne, (
            f"la ligne COPY de VERSION doit porter --chmod=644 (lu par appuser au "
            f"démarrage du socle ≥ 2.54) : {ligne!r}"
        )


def _lignes(chemin: Path) -> list[str]:
    return [l.strip() for l in chemin.read_text(encoding="utf-8").splitlines()]


def _index_derniere(lignes: list[str], prefixe: str) -> int:
    idx = [i for i, l in enumerate(lignes) if l.startswith(prefixe)]
    assert idx, f"aucune ligne `{prefixe}` "
    return idx[-1]


class TestModesNormalisesEnFinDeBuild:
    """Défense en profondeur : `COPY` préserve le mode hôte — un checkout en 600
    (umask 077 d'une session ou d'un tooling, invisible pour git) donne une
    image aux fichiers `root:600`, illisibles par l'utilisateur non-root de
    l'image (appuser côté socle, nginx côté frontend). Incident 31/12/2026
    (hôte externe, après une MAJ par fast-forward sous umask 077) : crash-loop
    de l'api. Chaque Dockerfile normalise donc `a+rX` APRÈS le dernier COPY,
    sous root, puis rend la main à l'utilisateur runtime."""

    FRONTEND = RACINE / "Dockerfile.frontend"

    def test_backend_chmod_apres_dernier_copy_puis_user_appuser(self):
        lignes = _lignes(DOCKERFILE)
        i_chmod = _index_derniere(lignes, "RUN chmod -R a+rX /app")
        i_copy = _index_derniere(lignes, "COPY")
        assert i_chmod > i_copy, "le chmod doit venir APRÈS le dernier COPY"
        i_user = _index_derniere(lignes, "USER ")
        assert i_user > i_chmod and lignes[i_user] == "USER appuser", (
            "l'image socle finit en USER appuser : le RUN doit s'exécuter sous root "
            "puis rendre la main à appuser (Config.User)"
        )
        i_root = _index_derniere(lignes, "USER root")
        assert i_root < i_chmod, "USER root requis avant le chmod (image socle non-root)"

    def test_frontend_chmod_apres_dernier_copy_avant_user_nginx(self):
        lignes = _lignes(self.FRONTEND)
        i_chmod = _index_derniere(lignes, "RUN chmod -R a+rX")
        i_copy = _index_derniere(lignes, "COPY")
        assert i_chmod > i_copy, "le chmod doit venir APRÈS le dernier COPY (html inclus)"
        i_user = _index_derniere(lignes, "USER ")
        assert i_user > i_chmod and lignes[i_user] == "USER nginx", (
            "le chmod doit précéder USER nginx"
        )
        ligne = lignes[i_chmod]
        assert "/usr/share/nginx/html" in ligne and "/etc/nginx" in ligne, (
            f"le chmod frontend doit couvrir les fichiers statiques ET la conf nginx : {ligne!r}"
        )
