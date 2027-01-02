#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

# =============================================================================
# Installation des hooks Git pour le projet
# =============================================================================
# Usage: ./scripts/install-hooks.sh
#
# Le répertoire des hooks est résolu par `git rev-parse --git-path hooks` :
# c'est le répertoire COMMUN du dépôt, là où Git les exécute, que `.git` soit
# un dossier (dépôt simple) ou un fichier (worktree lié, sous-module). Une
# copie périmée d'un hook est écrasée (réinstallation).
# =============================================================================

set -e

# Couleurs
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Récupérer le répertoire racine du projet
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
CUSTOM_HOOKS_DIR="$SCRIPT_DIR/git-hooks"

echo -e "${YELLOW}📦 Installation des hooks Git...${NC}"

# Vérifier que c'est bien un repo Git
if [ "$(git -C "$ROOT_DIR" rev-parse --is-inside-work-tree 2>/dev/null)" != "true" ]; then
    echo "❌ Ce n'est pas un dépôt Git ($ROOT_DIR). Initialisez avec 'git init' d'abord."
    exit 1
fi

# Répertoire des hooks : le répertoire commun du dépôt (worktree, sous-module).
# Chemin relatif (dépôt simple) → ancré sur la racine du projet.
HOOKS_DIR="$(git -C "$ROOT_DIR" rev-parse --git-path hooks)"
case "$HOOKS_DIR" in
    /*) ;;
    *)  HOOKS_DIR="$ROOT_DIR/$HOOKS_DIR" ;;
esac

# Créer le dossier hooks s'il n'existe pas
mkdir -p "$HOOKS_DIR"

# Installer chaque hook (une copie périmée est écrasée)
for hook in "$CUSTOM_HOOKS_DIR"/*; do
    if [ -f "$hook" ]; then
        hook_name=$(basename "$hook")
        target="$HOOKS_DIR/$hook_name"
        if [ -e "$target" ] && ! cmp -s "$hook" "$target"; then
            echo -e "${YELLOW}  ♻️  Hook '$hook_name' réinstallé (ancienne version écrasée)${NC}"
        fi
        cp -f "$hook" "$target"
        chmod +x "$target"
        echo -e "${GREEN}  ✅ Hook '$hook_name' installé${NC}"
    fi
done

echo -e "${GREEN}✅ Hooks Git installés avec succès !${NC}"
echo ""
echo "Les versions seront maintenant synchronisées automatiquement à chaque commit."
