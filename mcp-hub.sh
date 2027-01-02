#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)
#
# mcp-hub.sh v2 — serveur MCP hub consommé comme PAQUET (fin des copies hub_mcp/).
#
# Déclaré dans opencode.json (mcp.hub) : ["bash", "mcp-hub.sh"]. Chemins résolus
# depuis la position du script → insensible au cwd d'opencode (IDE, lanceur,
# sous-dossier) ; l'import de hub_mcp résout dans le venv partagé — plus
# aucun état supporté ne crée de copie locale (depuis la 2.43.0).
#
# - Version épinglée HUB_MCP_VERSION : env du process > .env (racine de l'app)
#   > défaut 0.17.2. Montée de version = changer la variable (cf. .env.example).
# - venv partagé du parc : ~/.local/share/poulidor/hub-mcp/venv (une install
#   pour N apps ; mismatch → réinstall idempotente, jamais de venv dupliqué).
# - Cache wheels : ~/.cache/poulidor/hub-mcp/ — wheel épinglé pré-chargé
#   depuis la release GitHub PUBLIQUE (hub-mcp absent de PyPI, aucun token),
#   puis `pip download "hub-mcp==<ver>" -d cache --find-links cache`
#   (dépendances PyPI à côté du wheel) et `pip install --no-index
#   --find-links` : offline après UN download ; le démarrage du serveur n'a
#   jamais besoin du réseau.
# - Source .secrets s'il existe (pattern v1 / hubctl) : HUB_BASE_URL,
#   HUB_ADMIN_USERNAME/PASSWORD disponibles même hors shell interactif.
#   .secrets reste gitignoré — aucun secret n'est affiché ni stocké dans le
#   venv/cache/sorties.
# - ensurepip absent (python3-venv manquant) → erreur explicite + hint apt,
#   exit 1 (miroir hubctl — pas de fallback pip --target).
#
# Sous-commande --check : exit 0 si la version installée (pip show dans le
# venv) == épinglée, sinon exit 1 avec message — parité CI avec l'ancien
# check de copie (cible Makefile : make hub-mcp-check).
#
# Mode TEST (factuel, zéro réseau / zéro écriture) : HUB_MCP_TEST_MODE=1 printe
# les commandes (préfixes TEST-MODE-CMD / TEST-MODE-EXEC) au lieu de les
# exécuter. HUB_MCP_TEST_INSTALLED_VERSION (version fictive ou « none ») et
# HUB_MCP_TEST_ENSUREPIP=0 simulent l'état du venv — lus UNIQUEMENT en mode
# test. Harnais : tests/test_mcp_hub_wrapper.sh.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$SCRIPT_DIR"

TEST_MODE="${HUB_MCP_TEST_MODE:-}"
VENV_DIR="${HOME}/.local/share/poulidor/hub-mcp/venv"
CACHE_DIR="${HOME}/.cache/poulidor/hub-mcp"
VENV_PY="$VENV_DIR/bin/python"
DEFAULT_VERSION="0.17.2"
APT_HINT="Sur Debian/Mint/Ubuntu : sudo apt install python3-venv (prérequis complets hubctl : python3 python3-venv python3-pip)"

# --- Sorties -----------------------------------------------------------------
info() { echo "mcp-hub.sh: $*"; }
err()  { echo "mcp-hub.sh: ✗ $*" >&2; }

# --- Secrets (pattern v1, inchangé) : jamais d'écho de leur contenu ----------
if [ -f "$APP_DIR/.secrets" ]; then
    # shellcheck disable=SC1091
    set -a
    . "$APP_DIR/.secrets"
    set +a
fi

# --- Version épinglée : env > .env > défaut (validée, jamais interprétée) ----
resolve_pinned_version() {
    local v="${HUB_MCP_VERSION:-}"
    if [ -z "$v" ] && [ -f "$APP_DIR/.env" ]; then
        v="$(sed -n 's/^[[:space:]]*HUB_MCP_VERSION=//p' "$APP_DIR/.env" | head -1 | tr -d ' \"'"'"'')"
    fi
    v="${v:-$DEFAULT_VERSION}"
    # Garde stricte : un spec pip mal formé ne doit jamais atteindre la ligne
    # de commande pip (injection) — PEP 440 simplifié X(.Y){1,2} + suffixe sûr.
    if ! printf '%s' "$v" | grep -Eq '^[0-9]+(\.[0-9]+){1,2}([.+-][A-Za-z0-9.-]+)?$'; then
        err "HUB_MCP_VERSION invalide : '$v' (format attendu X.Y.Z — cf. .env.example)"
        exit 1
    fi
    printf '%s' "$v"
}

# --- État du venv (sondé pour de vrai ; simulé uniquement en mode test) ------
installed_version() {
    if [ -n "$TEST_MODE" ] && [ -n "${HUB_MCP_TEST_INSTALLED_VERSION:-}" ]; then
        [ "$HUB_MCP_TEST_INSTALLED_VERSION" = "none" ] && return 0
        printf '%s' "$HUB_MCP_TEST_INSTALLED_VERSION"
        return 0
    fi
    [ -x "$VENV_PY" ] || return 0
    "$VENV_PY" -m pip show hub-mcp 2>/dev/null | sed -n 's/^Version: //p' | head -1
    return 0
}

ensurepip_available() {
    if [ -n "$TEST_MODE" ] && [ "${HUB_MCP_TEST_ENSUREPIP:-1}" = "0" ]; then
        return 1
    fi
    python3 -c 'import ensurepip' >/dev/null 2>&1
}

# --- Exécution des commandes mutantes (printées en mode test) ----------------
run_cmd() {
    if [ -n "$TEST_MODE" ]; then
        echo "TEST-MODE-CMD: $*"
    else
        "$@"
    fi
}

ensure_venv_ready() {
    # En mode test, « none » simule aussi un venv ABSENT (harnais hermétique :
    # indépendant de l'état réel du venv partagé de la machine).
    local venv_absent=0
    if [ ! -x "$VENV_PY" ] || { [ -n "$TEST_MODE" ] && [ "${HUB_MCP_TEST_INSTALLED_VERSION:-}" = "none" ]; }; then
        venv_absent=1
    fi
    if [ "$venv_absent" = "1" ]; then
        if ! ensurepip_available; then
            err "module ensurepip absent — création du venv impossible (paquet python3-venv manquant)."
            err "$APT_HINT"
            exit 1
        fi
        run_cmd python3 -m venv "$VENV_DIR"
    fi
}

install_pinned_version() {
    local ver=$1
    local wheel="hub_mcp-${ver}-py3-none-any.whl"
    # Release PUBLIQUE (mirroir poulidor-hub) : ni PyPI ni token — le paquet
    # hub-mcp n'existe pas sur l'index par défaut, le wheel épinglé est
    # pré-chargé dans le cache depuis l'URL de la release GitHub.
    local wheel_url="https://github.com/poulidor-hub/hub-mcp/releases/download/v${ver}/${wheel}"
    run_cmd mkdir -p "$CACHE_DIR"
    if ! run_cmd curl -fsSL "$wheel_url" -o "$CACHE_DIR/$wheel"; then
        info "download du wheel en échec — nouvel essai (retry 1/1)…"
        if ! run_cmd curl -fsSL "$wheel_url" -o "$CACHE_DIR/$wheel"; then
            err "téléchargement du wheel impossible (réseau ?). URL de référence :"
            err "$wheel_url"
            exit 1
        fi
    fi
    # Offline honnête : hub-mcp résolu depuis le wheel local du cache, ses
    # dépendances (PyPI) téléchargées à côté — l'install finale est 100%
    # offline (--no-index). Retry une fois, erreur explicite sinon.
    # Contrainte SDK : hub-mcp 0.17.x est écrit contre l'API mcp 1.x — sans
    # borne, pip résout mcp 2.x et le serveur crashe au démarrage
    # (Server.list_tools retiré en 2.x, constaté en live). À relâcher le jour
    # où hub-mcp migre vers mcp 2.x.
    if ! run_cmd "$VENV_PY" -m pip download "hub-mcp==$ver" "mcp>=1,<2" -d "$CACHE_DIR" --find-links "$CACHE_DIR"; then
        info "pip download des dépendances en échec — nouvel essai (retry 1/1)…"
        if ! run_cmd "$VENV_PY" -m pip download "hub-mcp==$ver" "mcp>=1,<2" -d "$CACHE_DIR" --find-links "$CACHE_DIR"; then
            err "pip download hub-mcp==$ver impossible (réseau ?). Release de référence :"
            err "$wheel_url"
            exit 1
        fi
    fi
    run_cmd "$VENV_PY" -m pip install --no-index --find-links "$CACHE_DIR" "hub-mcp==$ver" "mcp>=1,<2"
}

VER="$(resolve_pinned_version)"
INSTALLED="$(installed_version)"

# --- Sous-commande --check : parité CI (aucune mutation) ----------------------
if [ "${1:-}" = "--check" ]; then
    if [ -n "$INSTALLED" ] && [ "$INSTALLED" = "$VER" ]; then
        info "✅ hub-mcp $VER installé dans le venv partagé (épinglée : $VER)."
        exit 0
    fi
    err "hub-mcp installé : '${INSTALLED:-absent}' — version épinglée : $VER."
    err "Lancez 'bash mcp-hub.sh' (install automatique depuis le cache/release), puis re-vérifiez."
    exit 1
fi

# --- Démarrage du serveur -----------------------------------------------------
if [ -z "$INSTALLED" ] || [ "$INSTALLED" != "$VER" ]; then
    if [ -n "$TEST_MODE" ]; then
        info "mismatch (installée : '${INSTALLED:-absent}' ≠ épinglée : $VER) — installation…"
    fi
    ensure_venv_ready
    install_pinned_version "$VER"
fi

if [ -n "$TEST_MODE" ]; then
    echo "TEST-MODE-EXEC: $VENV_PY -m hub_mcp.server $*"
    exit 0
fi

info "hub-mcp $VER (venv partagé du parc) — démarrage du serveur MCP hub."
exec "$VENV_PY" -m hub_mcp.server "$@"
