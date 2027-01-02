# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""Titre de page = réglage runtime, plus une identité cuite au build.

Avant (gabarit < 2.48) : INITIALISE substituait `<title>` de `frontend/index.html`
par le nom de l'app → `index.html` portait l'identité et ne pouvait pas être une
copie pure. Désormais `APP_NAME` (`.env`) atteint l'image front par build arg
(`VITE_APP_NAME`, alimenté par compose) et `frontend/src/main.jsx` l'applique à
`document.title` ; le titre de `index.html` n'est qu'un défaut neutre.

Garde livrée aux apps (compose, Dockerfile.frontend et main.jsx y sont des
copies du gabarit). Conteneur api : seul `backend/` est dans l'image, pas de
compose à la racine → ignorée.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not (ROOT / "docker-compose.yml").is_file(),
    reason="docker-compose.yml absent de cet hôte (conteneur api) — garde du dépôt non applicable",
)


def test_app_name_flows_as_build_arg_and_runtime_title():
    for name in ("docker-compose.yml", "docker-compose.dev.yml"):
        assert "VITE_APP_NAME=${APP_NAME:-Mon Application}" in (ROOT / name).read_text()
    df = (ROOT / "Dockerfile.frontend").read_text()
    assert "ARG VITE_APP_NAME=Mon Application" in df and "ENV VITE_APP_NAME=$VITE_APP_NAME" in df
    assert "document.title" in (ROOT / "frontend/src/main.jsx").read_text()
