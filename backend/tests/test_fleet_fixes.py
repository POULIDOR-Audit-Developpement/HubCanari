# SPDX-License-Identifier: MIT
"""Corrections que la flotte portait et que le gabarit avait oubliées.

Constatées lors d'une adoption réelle : 23 à 28 apps du parc avaient corrigé
localement quatre défauts du gabarit — dont un sécurité (jetons SSO dans les
access logs nginx). Le gabarit les porte à son tour ; ces gardes livrées aux
apps empêchent leur retour.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    not (ROOT / "nginx.conf").is_file(), reason="nginx.conf absent (conteneur api)")


@pytest.mark.parametrize("name", ["nginx.conf", "nginx-ssl.conf"])
def test_nginx_never_logs_query_strings(name):
    """Ticket I1 : les jetons SSO transitent en query string — aucun access log ne
    doit les porter : format `noquery` (sans query string) sur tout le serveur."""
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "log_format noquery" in text, f"{name} : format noquery absent"
    servers = text.count("server {")
    assert servers >= 1
    assert text.count("access_log /var/log/nginx/access.log noquery;") == servers, (
        f"{name} : {servers} bloc(s) server, tous doivent logger en noquery")


def test_dev_frontend_image_gets_socle_sources():
    """`make dev` : l'image dev installe `@poulidor/hub-socle` (file:../socle) — les
    sources du socle doivent y être copiées avant npm install, et le contexte
    additionnel fourni par le compose dev."""
    df = (ROOT / "Dockerfile.frontend.dev").read_text(encoding="utf-8")
    copy, install = df.find("COPY --from=socle /frontend /socle/frontend"), df.find("RUN npm install")
    assert copy != -1 and install != -1 and copy < install, "COPY --from=socle absent ou après npm install"
    compose = (ROOT / "docker-compose.dev.yml").read_text(encoding="utf-8")
    assert re.search(r"additional_contexts:\s*\n\s*socle:\s*\.\./\.\./HUBsocle", compose)


def test_dockerignore_excludes_socle_symlink():
    """Le lien `socle` d'un checkout ne doit jamais entrer dans un contexte de build."""
    assert any(line.strip() == "socle" for line in (ROOT / ".dockerignore").read_text().splitlines())


def test_dockerignore_excludes_runtime_storage():
    """Résidus d'exécution locaux du socle (credentials M2M, cache JWKS, locks) écrits
    dans backend/storage quand l'app a tourné sur le poste : jamais dans l'image —
    COPY backend/ /app/ en faisait un /app/storage root:root, un volume neuf
    initialisé depuis l'image démarrait en stockage dégradé (/api/health 503)."""
    lines = [line.strip() for line in (ROOT / ".dockerignore").read_text().splitlines()]
    assert "backend/storage" in lines, "backend/storage absent du .dockerignore"
    assert "backend/uploads" in lines, "backend/uploads absent du .dockerignore"


def test_vite_config_has_app_extension_point():
    """Point d'extension app : frontend/vite.app.js (possédé par l'app, absent du
    gabarit) fournit des plugins Vite supplémentaires — vite.config.js doit le
    charger s'il existe, sans le référencer dans le manifeste."""
    cfg = (ROOT / "frontend" / "vite.config.js").read_text(encoding="utf-8")
    assert "vite.app.js" in cfg, "point d'extension vite.app.js absent de vite.config.js"
    assert "existsSync" in cfg, "le chargement de vite.app.js doit être conditionné à son existence"


def test_vite_app_js_is_app_owned():
    """vite.app.js est app-owned (comme app.mk / docker-compose.override.yml) :
    jamais livré par le gabarit, donc jamais classé dans template-manifest.yaml."""
    manifest = (ROOT / "template-manifest.yaml").read_text(encoding="utf-8")
    assert "vite.app.js" not in manifest, "vite.app.js ne doit pas être dans le manifeste (app-owned)"


def test_docker_tests_use_bounded_xdist_workers():
    """En conteneur, `auto` ouvrent trop de workers : les tests Docker ont leur plafond."""
    mk = (ROOT / "Makefile").read_text()
    assert re.search(r"^XDIST_DOCKER_WORKERS \?=", mk, re.M)
    docker_targets = re.findall(r"^(test-docker[\w-]*):[^\n]*\n((?:\t.*\n)+)", mk, re.M)
    assert docker_targets
    for _, recipe in docker_targets:
        if "pytest -n" in recipe:
            assert "$(XDIST_DOCKER_WORKERS)" in recipe, recipe
