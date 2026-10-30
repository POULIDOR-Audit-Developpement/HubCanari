# Design — Garde de fraîcheur d'image pour `make test-docker`

**Date :** 2026-08-22
**Statut :** validé (design approuvé par l'utilisateur)
**Périmètre :** `HUBapp_TEMPLATE_base` (Makefile + nouveau script Python)

## 1. Problème

`make test-docker` exécute `docker compose exec api python -m pytest -v`. En mode
production, le code backend est *baked* dans l'image (`COPY backend/ .` du
`Dockerfile.backend`, aucun montage de source). Si le code source a été modifié
sans rebuild, les tests s'exécutent silencieusement contre du **code périmé** —
fausse confiance, bugs de négligence.

## 2. Objectif

`make test-docker` et `make test-docker-cov` ne doivent jamais tester une image
périmée. Si la source est plus récente que le build de l'image, rebuild de
l'image api + recréation du conteneur **automatiquement** avant pytest
(auto-rebuild transparent, choix utilisateur A/A/A/A).

## 3. Décisions tranchées

| Question | Décision |
|---|---|
| Périmètre de surveillance | `backend/**` + `Dockerfile.backend` + `VERSION` (backend uniquement) |
| Action si périmé | Auto-rebuild transparent (pas d'échec, pas d'opt-out) |
| Détection | Comparaison d'horodatages : mtime source max vs `docker image inspect .Created` |
| `test-docker-cov` | Même garde (cible interne partagée) |

## 4. Composants

### 4.1 Script `ACTIONS/PYTHON/check_image_freshness.py`

Nouveau script, stdlib uniquement (convention du répertoire `ACTIONS/PYTHON/`).

1. **Calcul du mtime source max** parmi :
   - `backend/**` récursif ;
   - `Dockerfile.backend` ;
   - `VERSION`.
   Exclusions : `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `*.pyc`,
   `.coverage*`, `htmlcov/`, `backend/.venv/`, `backend/venv/`.
2. **Récupération de l'image** : `docker compose images -q api` (compose
   classique, pas le projet `-p X-ws` d'atelier), puis
   `docker image inspect --format {{.Created}}` → timestamp Unix.
3. **Codes de sortie :**
   - `0` — image fraîche (source ≤ build), **ou mode dev détecté** (§6) ;
   - `1` — image périmée : affiche la source la plus récente (chemin + mtime),
     la date de build de l'image, et un message d'action (« rebuild
     automatique… ») ;
   - `2` — erreur bloquante (docker injoignable, image introuvable alors que le
     conteneur tourne, etc.) : message explicite, pas de rebuild.

   Cas « image absente » (jamais buildée) = traité comme périmé (exit 1), pas
   comme une erreur : le rebuild est la bonne réponse.

   Cas « conteneur api inexistant » : le check dev (§6) est simplement sauté
   (pas de crash), on retombe dans la logique image fraîche/périmée normale.

### 4.2 Makefile

Nouvelle cible interne (ajoutée à `.PHONY`) :

```make
ensure-api-fresh:
	@python3 ACTIONS/PYTHON/check_image_freshness.py; rc=$$?; \
	if [ $$rc -eq 1 ]; then \
		$(MAKE) sync-env && $(COMPOSE) build api && $(COMPOSE) up -d api; \
	elif [ $$rc -ne 0 ]; then exit $$rc; fi
```

- `sync-env` n'est appelé **que dans la branche rebuild** (rafraîchit
  `APP_VERSION` si `VERSION` a changé — build arg du compose) ; le chemin
  nominal reste sans dépendance Hub.
- `build api` + `up -d api` : `depends_on` démarre postgres si nécessaire ;
  le frontend n'est pas touché.

Cibles modifiées :

```make
test-docker: ensure-api-fresh
	$(COMPOSE) exec api python -m pytest -v

test-docker-cov: ensure-api-fresh
	$(COMPOSE) exec api python -m pytest --cov=. --cov-report=term-missing -v
```

## 5. Comportement par scénario

| Situation | Comportement |
|---|---|
| Image à jour, conteneur up | pytest direct (comportement inchangé) |
| Source plus récente que l'image | Message → `sync-env` → `build api` → `up -d api` → pytest |
| Jamais buildé / image absente | Traité comme périmé → build + up |
| Source plus récente, conteneur down | Rebuild + `up -d api` → pytest (amélioration gratuite) |
| Image à jour, conteneur absent ou down | `docker compose images -q` ne liste rien (conteneur non créé) → traité comme périmé → rebuild (cache) + `up -d api` → pytest s'exécute (amélioration) |
| Mode dev (`make up-dev`) | Garde ignorée (exit 0), conteneur dev intact (§6) |
| Docker daemon down / erreur | Exit 2, message, pas de rebuild, make échoue |

## 6. Cas critique : mode dev

En mode dev, `docker-compose.dev.yml` monte `./backend:/app` → les tests sont
frais par construction. Un `$(COMPOSE) up -d api` aveugle recréerait le
conteneur **sans l'overlay dev** (perdre `--reload`, casser la session).

Le script inspecte donc le conteneur api actif (`docker inspect` → section
`Mounts`) : si un montage de source `backend` vers `/app` est détecté, il
affiche « mode dev détecté — garde ignorée » et sort `0` **sans rien toucher**.
Si le conteneur est arrêté mais existe, `docker inspect` fonctionne toujours
(inspect ne requiert pas un conteneur running) — on peut donc distinguer un
conteneur dev arrêté d'un conteneur prod.

## 7. Vérification (plan)

Testé dans l'app sandbox `APPS/test-template` après copie des fichiers
modifiés (Makefile + script) :

1. **Image fraîche** → `make test-docker` : aucun rebuild déclenché, tests verts.
2. **`touch backend/main.py`** → rebuild automatique visible puis tests verts.
3. **Mode dev** (`make up-dev`) → garde ignorée, `--reload` toujours actif
   après `make test-docker`.
4. **`make test-docker-cov`** → même comportement de garde.

## 8. Hors périmètre

- Propagation aux apps existantes du parc (via `migrate-app-template`).
- Garde sur l'image frontend (pytest ne l'exécute pas).
- Détection par hash de contenu (écartée : plomberie trop lourdre pour le gain).
- Release : bump + CHANGELOG du template au moment du push (procédure
  `release-on-main`, hors de ce design).
