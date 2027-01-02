# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

# ============================================================
# Makefile - HUBapp Template
# ============================================================
# Usage:
#   make help          Afficher l'aide
#   make dev           Lancer en mode développement (hot-reload + HMR)
#   make up-dev        Mode développement en arrière-plan
#   make up            Démarrer en mode production
#   make down          Arrêter les services
#   make test          Lancer les tests
#   make logs          Voir les logs
# ============================================================

# Charger les variables .env si le fichier existe.
# NB : les valeurs sont figées AU PARSING de make. sync-env (prérequis de build,
# up, dev) réécrit .env pendant la même invocation (APP_SOCLE_VERSION, APP_VERSION,
# ports…) : passé sync-env, l'environnement exporté est PÉRIMÉ. Les appels compose
# en sont protégés (cf. COMPOSE) ; une recette qui a besoin d'une valeur de .env
# après sync-env doit relire le fichier, pas l'environnement.
ifneq (,$(wildcard ./.env))
	include .env
	export
	# Clés du .env au format canonique `CLE=…` (le seul que sync-env écrit), hors
	# configuration du CLI et de compose (COMPOSE_*, DOCKER_*, proxys, BUILDKIT) :
	# sync-env ne les réécrit pas, on n'y touche pas — comportement inchangé.
	ENV_FILE_KEYS := $(filter-out COMPOSE_% DOCKER_% HTTP_PROXY HTTPS_PROXY NO_PROXY http_proxy https_proxy no_proxy BUILDKIT,$(shell sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' .env))
endif

.PHONY: pull help sync-env sync-hub-host ssl dev up-dev build up down down-dev \
        restart restart-api restart-frontend logs logs-api logs-db \
        ensure-api-fresh test test-outillage test-seq test-cov test-docker test-docker-cov \
        health health-detailed version \
        db-shell clean clean-all init ai-index bump-patch bump-minor bump-major \
        update-ds hub-mcp-check sync-skills sync-skills-check lint \
        print-compose manifest manifest-check \
        sync-template sync-template-apply

# docker-compose.override.yml : spécificités d'app (services, volumes historiques,
# réseaux propres) — possédé par l'app, hors manifeste ; le Makefile et les compose
# du gabarit restent des copies pures. Compose ne le fusionne PAS de lui-même dès
# qu'on passe -f : chaque variable COMPOSE* le porte, après les fichiers du gabarit
# (la cible HTTPS l'hérite via $(COMPOSE)). Les cibles propres à l'app vivent dans
# app.mk (inclus en dernière ligne).
OVERRIDE    := $(wildcard docker-compose.override.yml)

# docker compose lit .env lui-même, À CHAUD — mais l'environnement du shell prime
# sur .env pour son interpolation. Les clés du .env exportées par make (figées au
# parsing) écrasaient donc le .env fraîchement aligné par sync-env : à chaque
# montée, l'API était construite sur la version de socle précédente (il fallait
# lancer le build deux fois). → on retire ces clés de l'environnement de compose,
# qui relit le fichier. Sauf surcharge explicite `make build CLE=valeur`, qui reste
# prioritaire (origine « command line » : non retirée).
COMPOSE_ENV  = env $(foreach k,$(ENV_FILE_KEYS),$(if $(filter command line,$(origin $(k))),,-u $(k)))
COMPOSE      = $(COMPOSE_ENV) docker compose -f docker-compose.yml $(if $(OVERRIDE),-f $(OVERRIDE))
COMPOSE_DEV  = $(COMPOSE_ENV) docker compose -f docker-compose.yml -f docker-compose.dev.yml $(if $(OVERRIDE),-f $(OVERRIDE))

# Stamp du dernier rebuild api assuré (consommé par check_image_freshness.py)
STAMP_FILE   = .api-image.stamp

APP_SLUG ?= mon-app

help: ## Afficher cette aide
	@echo "╔══════════════════════════════════════════════════╗"
	@echo "║          HUBapp Template - Commandes            ║"
	@echo "╚══════════════════════════════════════════════════╝"
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

# === SSL / HTTPS ===

update-env: ## Fusionner les nouvelles clés du .env.example dans .env (sauvegarde auto, valeurs existantes préservées)
	@python3 scripts/update_env.py

pull: ## git pull sûr (manuel dev/banc) : stash auto → pull --ff-only → stash pop ; conflit = stash conservé
	@stashed=0; \
	if [ -n "$$(git status --porcelain)" ]; then \
		git stash push -u -m "make pull auto ($$(date '+%F %T'))" && stashed=1; \
	fi; \
	if ! git pull --ff-only; then \
		echo "❌ git pull --ff-only impossible (divergence ou commits locaux) — réalignez d'abord (git fetch, git status). Aucun merge automatique."; \
		if [ "$$stashed" -eq 1 ]; then git stash pop && echo "↩ Modifications locales restaurées (stash dépilé)."; fi; \
		exit 1; \
	fi; \
	if [ "$$stashed" -eq 1 ]; then \
		if git stash pop; then \
			echo "✅ À jour ; modifications locales réappliquées."; \
		else \
			echo "⚠️ Conflit en dépilant le stash : stash conservé (voir git stash list) — résolvez puis git stash drop manuellement."; \
			exit 1; \
		fi; \
	else \
		echo "✅ À jour."; \
	fi

sync-env: ## Allouer les ports via le Hub si absents, puis synchroniser FRONTEND_HTTPS_PORT et APP_VERSION
	@if [ ! -f .env ]; then cp .env.example .env && echo "🆕 Premier démarrage : .env créé depuis .env.example — adaptez APP_SLUG, HUB_HOST et les secrets (POSTGRES_PASSWORD) si besoin."; fi
	@python3 scripts/sync_socle_version.py || { echo "❌ Alignement socle requis — cf. message ci-dessus"; exit 1; }
	@python3 ACTIONS/PYTHON/sync_hub_host.py --quiet
	@python3 ACTIONS/PYTHON/allocate_ports.py || { echo "❌ Allocation des ports échouée"; exit 1; }
	@frontend_port=$$(grep -E '^FRONTEND_PORT=' .env | tail -n 1 | cut -d '=' -f2); \
	if ! echo "$$frontend_port" | grep -Eq '^[0-9]+$$'; then \
		echo "❌ FRONTEND_PORT invalide dans .env: '$$frontend_port'"; \
		exit 1; \
	fi; \
	app_version=$$(cat VERSION 2>/dev/null | tr -d '\r\n'); \
	if ! echo "$$app_version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$$'; then \
		echo "❌ VERSION invalide: '$$app_version'"; \
		exit 1; \
	fi; \
	frontend_https_port=$$((frontend_port + 1)); \
	if grep -q "^FRONTEND_HTTPS_PORT=" .env 2>/dev/null; then \
		sed -i "s/^FRONTEND_HTTPS_PORT=.*/FRONTEND_HTTPS_PORT=$$frontend_https_port/" .env; \
	else \
		echo "" >> .env; \
		echo "FRONTEND_HTTPS_PORT=$$frontend_https_port" >> .env; \
	fi; \
	if grep -q "^APP_VERSION=" .env 2>/dev/null; then \
		sed -i "s/^APP_VERSION=.*/APP_VERSION=$$app_version/" .env; \
	else \
		echo "APP_VERSION=$$app_version" >> .env; \
	fi; \
	echo "🔢 Ports synchronisés: HTTP=$$frontend_port, HTTPS=$$frontend_https_port"; \
	echo "🏷️ Version synchronisée: $$app_version"

sync-hub-host: ## Synchroniser l'IP du Hub (découverte auto, ou make sync-hub-host HUB_HOST=x.x.x.x)
ifeq ($(origin HUB_HOST),command line)
	@python3 ACTIONS/PYTHON/sync_hub_host.py --hub-host $(HUB_HOST)
else
	@python3 ACTIONS/PYTHON/sync_hub_host.py
endif

ssl: ## Générer les certificats SSL (pour HTTPS)
	@bash scripts/generate-ssl.sh

# === DÉVELOPPEMENT ===

dev: sync-env ## Lancer en mode développement (hot-reload backend + HMR frontend)
	$(COMPOSE_DEV) up --build -d
	$(COMPOSE_DEV) logs -f

up-dev: sync-env ## Démarrer le mode développement en arrière-plan
	$(COMPOSE_DEV) up --build -d

build: sync-env ## Construire les images Docker
	$(COMPOSE) build
	@touch $(STAMP_FILE)

up: sync-env ## Démarrer les services en arrière-plan (production)
	@frontend_port=$$(grep -E '^FRONTEND_PORT=' .env | tail -n 1 | cut -d '=' -f2); \
	frontend_https_port=$$(grep -E '^FRONTEND_HTTPS_PORT=' .env | tail -n 1 | cut -d '=' -f2); \
	https_enabled=$$(grep -E '^HTTPS_ENABLED=' .env | tail -n 1 | cut -d '=' -f2); \
	echo "🚀 Démarrage: HTTP=$$frontend_port, HTTPS=$$frontend_https_port, HTTPS_ENABLED=$$https_enabled"
	@https_enabled=$$(grep -E '^HTTPS_ENABLED=' .env | tail -n 1 | cut -d '=' -f2); \
	if [ "$$https_enabled" != "false" ]; then \
		bash scripts/generate-ssl.sh; \
		$(COMPOSE) -f docker-compose.https.yml up -d; \
	else \
		$(COMPOSE) up -d; \
	fi

down: ## Arrêter tous les services (prod ou dev)
	$(COMPOSE) down

down-dev: ## Arrêter les services lancés en mode dev
	$(COMPOSE_DEV) down

restart: ## Redémarrer tous les services
	$(COMPOSE) restart

restart-api: ## Redémarrer uniquement l'API
	$(COMPOSE) restart api

restart-frontend: ## Redémarrer uniquement le frontend
	$(COMPOSE) restart frontend

# === LOGS ===

logs: ## Voir les logs de tous les services
	$(COMPOSE) logs -f

logs-api: ## Voir les logs de l'API uniquement
	$(COMPOSE) logs -f api

logs-db: ## Voir les logs de PostgreSQL
	$(COMPOSE) logs -f postgres

# === TESTS ===

XDIST_WORKERS ?= auto
XDIST_DOCKER_WORKERS ?= 2   # en conteneur : plafond dédié (auto y ouvre trop de workers)

test: ## Lancer tous les tests du gabarit : backend (SQLite en mémoire, parallèle) + outillage (ACTIONS, scripts, harnois mcp-hub)
	cd backend && python3 -m pytest -n $(XDIST_WORKERS) -v
	$(MAKE) test-outillage

test-outillage: ## Tests d'outillage sans socle : ACTIONS/PYTHON, scripts autonomes, harnois mcp-hub (aussi jouée en CI)
	python3 -m pytest ACTIONS/PYTHON -q
	python3 scripts/test_update_env.py && python3 scripts/test_set_app_subnet.py
	HUB_MCP_TEST_MODE=1 bash tests/test_mcp_hub_wrapper.sh

test-seq: ## Tests pytest séquentiels (debug flaky / ordre-dépendant)
	cd backend && python3 -m pytest -v

lint: ## ESLint du frontend (no-undef, hooks, vars inutilisées) — lancé aussi par `npm run build`
	cd frontend && npm run lint

lint-classes: ## Détecter les classes fantômes (JSX vs build HUBCSS — voir HUBCSS/docs/CASCADE.md)
	cd frontend && npm run lint:classes

verify-ui: ## Smoke UI par styles calculés (Playwright) — make verify-ui APP=../MON_APP/frontend
	cd frontend && node scripts/verify-ui.mjs $(APP)

test-cov: ## Lancer les tests avec couverture (hôte)
	cd backend && python3 -m pytest -n $(XDIST_WORKERS) --cov=. --cov-report=html -v

ensure-api-fresh: ## (interne) Rebuilder l'image api si les sources sont plus récentes
	@case "$(MAKEFLAGS)" in *n*) echo "[dry-run] ensure-api-fresh sauté"; exit 0;; esac; \
	python3 ACTIONS/PYTHON/check_image_freshness.py; rc=$$?; \
	if [ $$rc -eq 1 ]; then \
		$(MAKE) sync-env && $(COMPOSE) build api && $(COMPOSE) up -d api && touch $(STAMP_FILE); \
	elif [ $$rc -ne 0 ]; then exit $$rc; fi

test-docker: ensure-api-fresh ## Lancer pytest dans le conteneur api (env Docker, image runtime)
	# --user 1000 (appuser) : le conteneur démarre en root sans DAC_OVERRIDE,
	# /app/storage (lock d'enregistrement) appartient à appuser → PermissionError sinon.
	$(COMPOSE) exec --user 1000 api python -m pytest -n $(XDIST_DOCKER_WORKERS) -v

test-docker-cov: ensure-api-fresh ## Pytest + couverture dans le conteneur api
	$(COMPOSE) exec --user 1000 api python -m pytest -n $(XDIST_DOCKER_WORKERS) --cov=. --cov-report=term-missing -v

# (test) Commande compose de production telle que `make build|up|down|logs` la lance —
# consommée par backend/tests/test_makefile_compose_env.py (override, .env à chaud).
print-compose:
	@echo $(COMPOSE)

# === SANTÉ ===

health: ## Vérifier le health check de l'API
	@curl -sf http://localhost:$${API_PORT:-9045}/api/health | python3 -m json.tool || echo "❌ API non accessible"

health-detailed: ## Health check détaillé
	@curl -sf http://localhost:$${API_PORT:-9045}/api/health/detailed | python3 -m json.tool || echo "❌ API non accessible"

version: ## Afficher la version
	@cat VERSION

# === BASE DE DONNÉES ===

db-shell: ## Ouvrir un shell PostgreSQL
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-app_user} -d $${POSTGRES_DB:-app_db}

# === NETTOYAGE ===

clean: ## Supprimer les conteneurs, volumes et caches
	$(COMPOSE) down -v
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .mypy_cache -exec rm -rf {} + 2>/dev/null || true

clean-all: clean ## Nettoyage complet (+ images Docker)
	$(COMPOSE) down -v --rmi local

# === INITIALISATION ===

init: ## Initialiser une nouvelle app depuis le template (déprécié : utilisez ACTIONS/PYTHON/INITIALISE.py)
	python3 ACTIONS/PYTHON/INITIALISE.py

ai-index: ## Régénérer AI_INDEX.md (carte symboles pour assistants IA)
	python3 scripts/generate_ai_index.py

# === VERSION ===

bump-patch: ## Incrémenter la version patch (x.y.Z)
	python3 scripts/bump_version.py patch
	@if [ -f scripts/build_manifest.py ]; then $(MAKE) --no-print-directory manifest; fi

bump-minor: ## Incrémenter la version minor (x.Y.0)
	python3 scripts/bump_version.py minor
	@if [ -f scripts/build_manifest.py ]; then $(MAKE) --no-print-directory manifest; fi

bump-major: ## Incrémenter la version major (X.0.0)
	python3 scripts/bump_version.py major
	@if [ -f scripts/build_manifest.py ]; then $(MAKE) --no-print-directory manifest; fi

# === MANIFESTE (gabarit : scripts/build_manifest.py n'est pas livré aux apps) ===
# template-manifest.yaml classe tout fichier suivi du gabarit (COPY, MERGE, …) et
# enregistre le sha256 des copies pures ; INITIALISE l'applique, la CI le vérifie.

manifest: ## (gabarit) Régénérer template-manifest.yaml — tout fichier suivi classé, hashes des copies pures
	@if [ -f scripts/build_manifest.py ]; then python3 scripts/build_manifest.py; else echo "manifest : gabarit seulement (scripts/build_manifest.py absent d'une app)"; fi

manifest-check: ## (gabarit, CI) Vérifier le manifeste — fichier suivi non classé ou hash périmé → échec
	@if [ -f scripts/build_manifest.py ]; then python3 scripts/build_manifest.py --check; else echo "manifest-check : gabarit seulement (scripts/build_manifest.py absent d'une app) — rien à vérifier"; fi

# === DESIGN SYSTEM (HUBCSS seed) ===

update-ds: ## Synchroniser le seed HUBCSS (vendor, sha256 vérifiés) — source : ../../HUBCSS, HUBCSS_DIR ou --from
	@python3 scripts/update_design_system.py
	@if [ -f scripts/build_manifest.py ]; then $(MAKE) --no-print-directory manifest; fi

# === OUTILLAGE HUB (MCP consommé comme paquet) ===
# Plus aucune copie hub_mcp/ dans le dépôt (fin des copies + du re-stamp MIT) :
# mcp-hub.sh installe le paquet hub-mcp publié (releases publiques
# poulidor-hub/hub-mcp) dans le venv partagé du parc
# (~/.local/share/poulidor/hub-mcp/venv), épinglé par HUB_MCP_VERSION
# (.env / .env.example, défaut 0.17.2). Offline après le premier download
# (cache ~/.cache/poulidor/hub-mcp/). Le plugin opencode
# (.opencode/plugins/hub.ts) reste vendu avec le template — source de vérité :
# CE dépôt (les apps le reçoivent au scaffold/migration ; la copie du
# méta-repo ne doit JAMAIS écraser celle du template).

hub-mcp-check: ## Vérifier que hub-mcp installé (venv partagé) == HUB_MCP_VERSION épinglée (CI)
	@bash mcp-hub.sh --check

# === MISE À NIVEAU DU GABARIT (sync-template) ===
# scripts/sync_template.py est livré aux apps (COPY) : il compare la copie du
# manifeste portée par l'app au gabarit du parc — HUBTEMPLATE_DIR, sinon trouvé
# en remontant depuis l'app. `--check` est en lecture seule stricte ; `--apply`
# n'écrit jamais .env, ne commite rien, sauvegarde tout ce qu'il remplace sous
# .sync-template/<horodatage>/ et n'avance le pin APP_TEMPLATE_VERSION que s'il
# a changé quelque chose. Conventions (fichiers possédés par l'app, adoption
# d'une app ancienne) : docs/SYNC_TEMPLATE.md.

HUBTEMPLATE_DIR ?= $(wildcard ../../HUBapp_TEMPLATE_base)

sync-template: ## État de l'app face au gabarit du parc (lecture seule ; exit 1 si écart) — source : HUBTEMPLATE_DIR, sinon détectée
	@HUBTEMPLATE_DIR="$(HUBTEMPLATE_DIR)" python3 scripts/sync_template.py --check

sync-template-apply: ## Mettre l'app à niveau du gabarit (sauvegarde .sync-template/, jamais .env) — lancer sync-template d'abord ; cf. docs/SYNC_TEMPLATE.md
	@HUBTEMPLATE_DIR="$(HUBTEMPLATE_DIR)" python3 scripts/sync_template.py --apply

# === SKILLS (.opencode/skills — miroir du socle) ===
# Le socle HUBsocle (.opencode/skills) est la SOURCE DE VÉRITÉ des skills d'app ;
# cette copie du gabarit est un MIROIR resynchronisé (make sync-skills), conservé
# ici pour que le scaffold (copie du dépôt entier) fournisse les skills même en
# clone autonome du gabarit. Les apps scaffoldées réutilisent les mêmes cibles
# (chemin du socle surchargeable).

HUBSOCLE_DIR ?= $(wildcard ../HUBsocle ../../HUBsocle)
SKILLS_SRC    = $(HUBSOCLE_DIR)/.opencode/skills
SKILLS_DST    = .opencode/skills

sync-skills: ## Resynchroniser .opencode/skills/ depuis le socle (HUBSOCLE_DIR, défaut ../HUBsocle ou ../../HUBsocle) ; n'efface pas les skills locaux absents du socle
	@if [ ! -d "$(SKILLS_SRC)" ]; then \
		echo "❌ Source absente : $(SKILLS_SRC) — socle introuvable ou sans .opencode/skills (branche skills non fusionnée ?)"; \
		echo "   Surcharger le chemin : make sync-skills HUBSOCLE_DIR=<chemin vers HUBsocle>"; \
		exit 1; \
	fi; \
	n=0; \
	for skill in "$(SKILLS_SRC)"/*/; do \
		[ -d "$$skill" ] || continue; \
		name=$$(basename "$$skill"); \
		rm -rf "$(SKILLS_DST)/$$name"; \
		cp -a "$$skill" "$(SKILLS_DST)/$$name"; \
		echo "  ↺ $$name"; \
		n=$$((n + 1)); \
	done; \
	if [ "$$n" -eq 0 ]; then \
		echo "❌ Aucun skill dans $(SKILLS_SRC) — chemin du socle probablement erroné."; \
		exit 1; \
	fi; \
	echo "✅ $$n skills resynchronisés depuis $(SKILLS_SRC)"
	@if [ -f scripts/build_manifest.py ]; then $(MAKE) --no-print-directory manifest; fi

sync-skills-check: ## Vérifier la parité .opencode/skills/ ↔ socle sans écrire (échec si dérive ou source absente)
	@if [ ! -d "$(SKILLS_SRC)" ]; then \
		echo "❌ Source absente : $(SKILLS_SRC) — socle introuvable ou sans .opencode/skills (branche skills non fusionnée ?)"; \
		echo "   Surcharger le chemin : make sync-skills-check HUBSOCLE_DIR=<chemin vers HUBsocle>"; \
		exit 1; \
	fi; \
	if diff -rq "$(SKILLS_SRC)" "$(SKILLS_DST)" >/dev/null 2>&1; then \
		echo "✅ $(SKILLS_DST)/ identique au socle ($(SKILLS_SRC))"; \
	else \
		echo "❌ Dérive entre $(SKILLS_DST)/ et le socle ($(SKILLS_SRC)) :"; \
		diff -rq "$(SKILLS_SRC)" "$(SKILLS_DST)" | sed 's/^/    /'; \
		exit 1; \
	fi

# === SPÉCIFICITÉS D'APP ===
# Les cibles et variables propres à une app vivent dans app.mk — jamais dans ce
# fichier, qui est une copie pure du gabarit (byte-identique dans toute app à
# niveau). `-include` : facultatif, aucune erreur sans le fichier. Inclus en
# dernier : les cibles `## ` de l'app apparaissent dans `make help`.
-include app.mk
