#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)
#
# Tests factuels du wrapper mcp-hub.sh (harnais bash minimal — pas de pytest).
#
# Le wrapper tourne en HUB_MCP_TEST_MODE=1 : les commandes mutantes (venv,
# pip download / pip install) et l'exec final sont PRINTÉS (préfixes
# TEST-MODE-CMD / TEST-MODE-EXEC) au lieu d'être exécutés — zéro réseau,
# zéro écriture. L'état du venv est simulé via HUB_MCP_TEST_INSTALLED_VERSION
# (version fictive ou « none ») et HUB_MCP_TEST_ENSUREPIP=0.
#
# Usage : bash tests/test_mcp_hub_wrapper.sh   (exit 0 = tout vert)
# Vérification RÉELLE (install + import hors cwd) : bash mcp-hub.sh --help
# depuis un autre répertoire — hors harnais (cf. docs/HUB_MCP.md).

set -u
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WRAPPER=./mcp-hub.sh

PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "  ✅ $1"; }
ko() { FAIL=$((FAIL + 1)); echo "  ❌ $1"; }

# assert_contains <label> <haystack> <needle>
assert_contains() {
    if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else ko "$1 (absent : $3)"; fi
}

# assert_not_contains <label> <haystack> <needle>
assert_not_contains() {
    if printf '%s' "$2" | grep -qF -- "$3"; then ko "$1 (présent alors qu'interdit : $3)"; else ok "$1"; fi
}

# assert_rc <label> <attendu> <obtenu>
assert_rc() {
    if [ "$2" = "$3" ]; then ok "$1"; else ko "$1 (attendu $2, obtenu $3)"; fi
}

# run_wrapper <env...> -- <args wrapper...> : remplit OUT / ERR / RC
run_wrapper() {
    local envs=()
    while [ $# -gt 0 ] && [ "$1" != "--" ]; do envs+=("$1"); shift; done
    [ $# -gt 0 ] && shift
    OUT=$(env "${envs[@]}" bash "$WRAPPER" "$@" 2>"$ERRTMP")
    RC=$?
    ERR=$(cat "$ERRTMP")
}

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ABS_WRAPPER="$REPO_ROOT/mcp-hub.sh"

ERRTMP=$(mktemp)
trap 'rm -f "$ERRTMP"' EXIT

VENV_PY="$HOME/.local/share/poulidor/hub-mcp/venv/bin/python"
CACHE_DIR="$HOME/.cache/poulidor/hub-mcp"

echo "— Cas 1 : version installée == épinglée → démarre direct, ZÉRO download —"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.17.0 HUB_MCP_VERSION=0.17.0 -- --help
assert_rc "exit 0" 0 "$RC"
assert_contains "exec depuis le python du VENV" "$OUT" "TEST-MODE-EXEC: $VENV_PY -m hub_mcp.server --help"
assert_not_contains "aucune commande pip download" "$OUT" "pip download"
assert_not_contains "aucune commande pip install" "$OUT" "pip install"

echo "— Cas 2 : mismatch → pip download PUIS pip install --no-index, puis démarre —"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.16.0 HUB_MCP_VERSION=0.17.0 -- --help
assert_rc "exit 0" 0 "$RC"
assert_contains "wheel épinglé téléchargé depuis la release GitHub publique" "$OUT" "github.com/poulidor-hub/hub-mcp/releases/download/v0.17.0/hub_mcp-0.17.0-py3-none-any.whl"
assert_contains "download épinglé hub-mcp==0.17.0" "$OUT" "pip download hub-mcp==0.17.0"
assert_contains "download vers le cache parc" "$OUT" "-d $CACHE_DIR"
assert_contains "install OFFLINE (--no-index)" "$OUT" "pip install --no-index --find-links $CACHE_DIR"
assert_contains "SDK mcp borné à l'API 1.x (hub-mcp 0.17.x cassé par mcp 2.x)" "$OUT" "mcp>=1,<2"
assert_contains "install cible la version épinglée" "$OUT" "hub-mcp==0.17.0"
assert_contains "démarrage après install" "$OUT" "TEST-MODE-EXEC: $VENV_PY -m hub_mcp.server --help"
DL_LINE=$(printf '%s' "$OUT" | grep -n "pip download" | head -1 | cut -d: -f1)
INS_LINE=$(printf '%s' "$OUT" | grep -n "pip install" | head -1 | cut -d: -f1)
EXE_LINE=$(printf '%s' "$OUT" | grep -n "TEST-MODE-EXEC" | head -1 | cut -d: -f1)
if [ -n "$DL_LINE" ] && [ -n "$INS_LINE" ] && [ -n "$EXE_LINE" ] \
    && [ "$DL_LINE" -lt "$INS_LINE" ] && [ "$INS_LINE" -lt "$EXE_LINE" ]; then
    ok "ordre download → install → démarrage"
else
    ko "ordre download → install → démarrage (dl=$DL_LINE ins=$INS_LINE exe=$EXE_LINE)"
fi

echo "— Cas 3 : ensurepip absent → erreur explicite + hint apt, exit 1 —"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_ENSUREPIP=0 HUB_MCP_TEST_INSTALLED_VERSION=none -- --help
assert_rc "exit 1" 1 "$RC"
assert_contains "hint apt python3-venv (stdout+stderr)" "$OUT$ERR" "apt install python3-venv"
assert_not_contains "aucun démarrage" "$OUT" "TEST-MODE-EXEC"

echo "— Cas 4 : aucun secret dans la sortie (tous les cas) —"
ValeurFictive='S3cr3t-D0ummy-4271'
run_wrapper \
    HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.16.0 HUB_MCP_VERSION=0.17.0 \
    HUB_ADMIN_PASSWORD="$ValeurFictive" HUB_ADMIN_USERNAME="admin-factice" \
    HUB_BASE_URL="https://hub.example/$ValeurFictive" -- --help
assert_not_contains "secret absent (cas mismatch)" "$OUT$ERR" "$ValeurFictive"
assert_not_contains "username absent (cas mismatch)" "$OUT$ERR" "admin-factice"
run_wrapper \
    HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_ENSUREPIP=0 HUB_MCP_TEST_INSTALLED_VERSION=none \
    HUB_ADMIN_PASSWORD="$ValeurFictive" -- --help
assert_not_contains "secret absent (cas ensurepip absent)" "$OUT$ERR" "$ValeurFictive"

echo "— Cas 5 : import hors cwd — le module résout DANS le venv, jamais en local —"
mkdir -p /tmp/opencode/hub-mcp-wrapper-cwd
OUT=$(cd /tmp/opencode/hub-mcp-wrapper-cwd \
    && HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.17.0 HUB_MCP_VERSION=0.17.0 \
    bash "$ABS_WRAPPER" --help 2>"$ERRTMP")
RC=$?
ERR=$(cat "$ERRTMP")
assert_rc "exit 0 depuis un autre répertoire" 0 "$RC"
assert_contains "python résolu dans le venv partagé" "$OUT" "TEST-MODE-EXEC: $VENV_PY -m hub_mcp.server --help"
assert_not_contains "aucun chemin relatif hub_mcp local" "$OUT" "./hub_mcp"

echo "— Cas 6 : --check — parité CI (exit 0 si installé == épinglée) —"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.17.0 HUB_MCP_VERSION=0.17.0 -- --check
assert_rc "--check verte (versions égales)" 0 "$RC"
assert_contains "--check affiche la version" "$OUT" "0.17.0"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=0.16.0 HUB_MCP_VERSION=0.17.0 -- --check
assert_rc "--check rouge (mismatch)" 1 "$RC"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=none -- --check
assert_rc "--check rouge (venv absent)" 1 "$RC"

echo "— Cas 7 : HUB_MCP_VERSION surchargée (env) + garde anti-injection —"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=none HUB_MCP_VERSION=9.9.9 -- --help
assert_contains "download cible la version surchargée" "$OUT" "pip download hub-mcp==9.9.9"
run_wrapper HUB_MCP_TEST_MODE=1 HUB_MCP_TEST_INSTALLED_VERSION=none \
    HUB_MCP_VERSION='0.17.0; rm -rf /' -- --help
assert_rc "version invalide rejetée (exit 1)" 1 "$RC"
assert_not_contains "aucune commande pip avec une version non validée" "$OUT" "pip"

echo
echo "Résultat : $PASS vert(s), $FAIL rouge(s)"
[ "$FAIL" -eq 0 ] || exit 1
exit 0
