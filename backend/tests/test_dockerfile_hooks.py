# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""Hooks de build Docker par fichiers de données, pas par édition du Dockerfile.

Au moins 7 apps du parc ajoutent des paquets système ou Python dans leur
`Dockerfile.backend` : le fichier cesse d'être une copie pure du gabarit. Désormais
la spécificité vit dans deux fichiers de données, possédés par l'app (spec
« copies pures » §6.6) :

- `backend/apt-packages.txt` — paquets système installés dans le bloc `USER root`
  du `Dockerfile.backend` (copié par `COPY backend/ /app/` → `/app/apt-packages.txt`) ;
- `backend/requirements-app.txt` — `pip install -r` dans le même bloc.

Absents (cas du gabarit et de la plupart des apps) : no-op, image inchangée. Les
deux lignes sont conditionnelles (`if [ -f … ]`) et doivent rester dans le bloc
root, avant `chmod a+rX` et le retour à `appuser`. `.dockerignore` ne doit jamais
les exclure du contexte de build.
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DF = ROOT / "Dockerfile.backend"

# Conteneur (/app/tests/) : parents[2] vaut / — pas de Dockerfile dans l'image
# (même convention que test_dockerfile_version_readable, garde sœur).
pytestmark = pytest.mark.skipif(not DF.is_file(), reason="conteneur api")


def _root_block(text: str) -> str:
    m = re.search(r"USER root\n(.*?)\nUSER appuser", text, re.S)
    assert m, "bloc USER root … USER appuser absent"
    return m.group(1)


def test_backend_hooks_install_optional_packages_in_root_block():
    block = _root_block(DF.read_text())
    assert "/app/apt-packages.txt" in block and "apt-get install" in block
    assert "/app/requirements-app.txt" in block and "pip install" in block
    assert block.count("if [ -f") == 2          # conditionnels : absents = no-op


def test_dockerignore_keeps_hook_files():
    di = (ROOT / ".dockerignore").read_text()
    for bad in ("apt-packages.txt", "requirements-app.txt", "*.txt"):
        assert bad not in di


def _apt_pipeline(packages_file: Path) -> str:
    """Rejoue la ligne d'installation du Dockerfile avec un fichier de paquets donné."""
    block = _root_block(DF.read_text())
    line = next(l for l in block.splitlines() if l.strip().startswith("RUN ") and "apt-packages.txt" in l).strip()
    cmd = line[len("RUN "):].replace("/app/apt-packages.txt", str(packages_file))
    cmd = cmd.replace("apt-get update && ", "").replace("apt-get install", "echo apt-get install")
    cmd = cmd.replace(" && rm -rf /var/lib/apt/lists/*", "")
    return subprocess.run(["sh", "-c", cmd], capture_output=True, text=True).stdout.strip()


def test_apt_hook_ignores_comment_and_blank_lines(tmp_path):
    """`apt-packages.txt` se commente comme n'importe quelle liste : une ligne `#` ou
    vide ne doit pas partir dans `apt-get install` (sinon le build casse)."""
    f = tmp_path / "apt-packages.txt"
    f.write_text("# paquets système\n\njq\n  # indenté\nsix\n")
    assert _apt_pipeline(f) == "apt-get install -y --no-install-recommends jq six"


def test_apt_hook_is_noop_on_comment_only_file(tmp_path):
    f = tmp_path / "apt-packages.txt"
    f.write_text("# rien à installer\n")
    assert _apt_pipeline(f) == ""
