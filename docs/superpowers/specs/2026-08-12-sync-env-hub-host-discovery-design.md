# Design — Découverte et synchronisation automatique de l'IP du Hub via `sync-env`

- **Date** : 12 août 2026
- **Statut** : Validé (brainstorming), en attente de plan d'implémentation
- **Composant** : `HUBapp_TEMPLATE_base/` (Makefile + `ACTIONS/PYTHON/`)
- **Bump de version prévu** : `2.10.0` → `2.11.0` (feat → minor)

---

## 1. Contexte & problème

Le template application stocke `HUB_HOST` (IP/hostname du serveur Hub) de manière **statique** dans son `.env`. Cette valeur est écrite une fois à l'initialisation (`INITIALISE.py`) puis plus jamais mise à jour. Or, plusieurs composants en dépendent à l'exécution :

- `nginx.conf` / `nginx-ssl.conf` : `proxy_pass http://${HUB_HOST}:${HUB_API_PORT}/` (substitué au démarrage du conteneur frontend par `docker-entrypoint.sh`).
- `backend/config.py` : construit `hub_api_url`, `hub_api_internal_url`, `hub_frontend_url` ; fallback `APP_HOST → HUB_HOST` quand `APP_HOST` est vide.
- `backend/hub_client.py` : tous les appels au Hub (register, M2M, JWKS, discover) passent par `hub_api_internal_url`.
- `ACTIONS/PYTHON/allocate_ports.py` : appelle `POST {HUB_HOST}:{HUB_API_PORT}/api/apps/allocate-ports`.

**Conséquence** : si le serveur change d'IP (rebox, DHCP, migration machine — scénario principal du parc, hub et apps sur le même serveur), `HUB_HOST` doit être corrigé **manuellement** dans le `.env` de chaque app. Aucun mécanisme ne synchronise.

### Ressources inexploitées identifiées

- Le Hub expose `GET /api/config/hub-host` qui retourne son IP **résolue** (`get_hub_host()` = `HUB_HOST` configuré ou IP auto-détectée). Endpoint existant, **non consommé** par le template.
- `backend/hub_auth.py` invalide déjà automatiquement le cache JWKS si `hub_api_internal_url` change → pas d'action manuelle côté backend après un changement d'IP.
- Le Hub renvoie `hub_host` dans la réponse de `POST /api/apps/register`, mais `hub_client.py` l'ignore.

---

## 2. Objectifs & non-objectifs

### Objectifs

- **Auto-réparation** : quand le serveur change d'IP (hub + apps sur le même serveur), `make sync-env` (donc `make up` / `make dev` / `make build`) découvre et met à jour `HUB_HOST` automatiquement, sans saisie.
- **Action explicite guidée** : une commande `make sync-hub-host` pour gérer intentionnellement un changement d'IP, avec prompt de secours si la découverte échoue.
- **Override non-interactif** : `make sync-hub-host HUB_HOST=x.x.x.x` pour CI/scripts et multi-serveur.
- **Robustesse** : `make up` n'est **jamais** bloqué par un prompt, même si le Hub est injoignable.
- **Stabilité multi-serveur** : une app distante (sur un autre serveur que le Hub) ne doit pas voir son `HUB_HOST` écrasé intempestivement.
- **Propreté** : corriger l'audit du `.PHONY` du Makefile (cibles manquantes).

### Non-objectifs

- **Pas** de verrou explicite via une nouvelle variable d'environnement (YAGNI — la logique est auto-stable, voir §6).
- **Pas** de modification de `APP_HOST` ou `HUB_INTERNAL_HOST` (résolution dynamique existante conservée).
- **Pas** de propagation automatique aux apps déjà déployées dans `APPS/` (hors-scope, rôle du skill `migrate-app-template` dans un cycle ultérieur).
- **Pas** de modification du Hub (`HUB_base/`) — l'endpoint `/api/config/hub-host` existe déjà et suffit.
- **Pas** de gestion HTTPS pour l'interrogation du Hub : on interroge le Hub en HTTP sur son port API (`HUB_API_PORT`).

---

## 3. Décisions de design (récapitulatif validé)

| # | Décision | Alternative écartée |
|---|---|---|
| D1 | **Scénario cible principal** : hub + apps sur le même serveur ; multi-serveur en override manuel. | Découverte distante complexe (B). |
| D2 | **Mécanisme de découverte** : interrogation réseau de `GET /api/config/hub-host` via candidats ordonnés. | Lecture du `.env` du Hub (layout fragile, `HUB_HOST` peut être vide). |
| D3 | **Moment du prompt** : `sync-env` silencieux (γ) ; cible dédiée `sync-hub-host` pour le prompt. | Prompt dans `sync-env` (bloquerait `make up`). |
| D4 | **Implémentation** : nouveau script Python dédié `ACTIONS/PYTHON/sync_hub_host.py`. | Étendre `allocate_ports.py` (fourre-tout) ou shell inline (non testable). |

---

## 4. Architecture

### 4.1 Nouveau script `ACTIONS/PYTHON/sync_hub_host.py`

Un script autonome, réutilisable par `sync-env` (mode silencieux) et `sync-hub-host` (mode interactif). Pas de dépendance externe (stdlib uniquement : `argparse`, `json`, `socket`, `sys`, `urllib.request`, `pathlib`).

#### Fonctions internes

```python
ENV_PATH = Path(__file__).resolve().parents[2] / ".env"

def read_env(path: Path) -> dict:
    """Parse un .env (clé=valeur), ignore commentaires/lignes vides. Comme allocate_ports.py."""

def set_env_var(path: Path, key: str, value: str) -> bool:
    """Écrit key=value. Retourne True si la valeur a changé (pour éviter réécriture inutile)."""

def get_local_ip() -> str | None:
    """Détection IP locale via socket UDP vers 8.8.8.8:80.
    Exclut les IP 172.x (internes Docker). Comme backend/config.py get_docker_host_ip()."""

def query_hub_host(host: str, port: str, timeout: float) -> str | None:
    """GET http://{host}:{port}/api/config/hub-host → retourne le champ 'host' du JSON, ou None."""

def discover_hub_host(candidates: list[str], hub_api_port: str, timeout: float = 1.5) -> str | None:
    """Itère les candidats dans l'ordre, retourne le 1er 'host' non-None. None si tous injoignables."""
```

#### CLI (argparse)

```
python3 ACTIONS/PYTHON/sync_hub_host.py [--quiet] [--hub-host X]
```

- `--quiet` : mode silencieux non-bloquant (utilisé par `sync-env`). N'affiche rien si rien ne change ; n'échoue jamais (exit 0 même si injoignable).
- mode par défaut (interactif) : prompt de secours si découverte échoue.
- `--hub-host X` : écrit directement la valeur, **saute la découverte**.

#### Logique `main()`

1. Lire `.env`. `hub_api_port = env.get("HUB_API_PORT", "8000") or "8000"`. `current = env.get("HUB_HOST", "").strip()`.
2. Si `--hub-host` fourni : écrire (si différent de `current`), message, exit 0.
3. Sinon, construire la **liste ordonnée de candidats** (dédoublonnée en préservant l'ordre, filtrée des vides/`None`) :
   1. `current` (HUB_HOST courant, si non vide)
   2. `localhost`
   3. `127.0.0.1`
   4. IP locale détectée (`get_local_ip()`)
   5. `host.docker.internal` (last resort, pour rares contextes conteneurisés)
4. `discovered = discover_hub_host(candidates, hub_api_port, timeout=1.5)`.
5. **Si `discovered`** :
   - Si `discovered != current` : `set_env_var(ENV_PATH, "HUB_HOST", discovered)`, afficher `🔄 HUB_HOST mis à jour: <current> → <discovered>`.
   - Si `discovered == current` : en `--quiet` → silence total ; en interactif → `✅ HUB_HOST déjà à jour (<current>)`.
   - exit 0.
6. **Si `None` (injoignable)** :
   - En `--quiet` → silence, on garde `current`, exit 0.
   - En interactif → prompt : `❌ Hub injoignable via les candidats connus. Saisissez la nouvelle IP/hostname (Entrée = garder '<current>', Ctrl+C = annuler) :`. Si saisie non vide → écrire (si différent). exit 0.

**Exit codes** : `0` dans tous les cas de fonctionnement normal (y compris injoignable en `--quiet`). `1` uniquement pour une erreur fatale (`.env` illisible) — cas improbable.

### 4.2 Flow de découverte — ordre des candidats et timeout

L'ordre est **optimisé pour le cas nominal** (« rien n'a changé ») : un seul appel rapide au candidat #1 (`HUB_HOST` courant), qui répond immédiatement avec la même IP → court-circuit, pas d'écriture.

| Rang | Candidat | Raison |
|---|---|---|
| 1 | `HUB_HOST` courant | Le plus probable de répondre ; court-circuit si rien n'a changé. |
| 2 | `localhost` | Hub sur le même serveur (scénario A). |
| 3 | `127.0.0.1` | Variante IPv4 explicite. |
| 4 | IP locale détectée | Résout l'interface principale du serveur (utile si `localhost` est filtré). |
| 5 | `host.docker.internal` | Last resort si lancé depuis un conteneur. |

- **Timeout** : 1.5 s par candidat. Arrêt au premier qui répond (`query_hub_host` retourne non-`None`).
- **Critère de mise à jour** : on n'écrit `HUB_HOST` que si l'IP découverte **diffère** de la valeur courante (`set_env_var` retourne `False` si identique → pas de réécriture, timestamp du fichier préservé).
- **Pas d'œuf/poule** : sur le même serveur (scénario A), le Hub reste joignable en local via `localhost`/IP locale même après un changement d'IP publique.

### 4.3 Intégration dans `sync-env` (Makefile)

La découverte d'IP devient la **première étape** de `sync-env`, avant `allocate_ports.py`, afin que l'allocation de ports utilise un `HUB_HOST` frais.

Nouvel ordre de `sync-env` :

1. `python3 ACTIONS/PYTHON/sync_hub_host.py --quiet` — découverte IP silencieuse (NOUVEAU)
2. `python3 ACTIONS/PYTHON/allocate_ports.py` — allocation ports si absents (existant)
3. Synchro `FRONTEND_HTTPS_PORT = FRONTEND_PORT + 1` (existant)
4. Synchro `APP_VERSION` depuis `VERSION` (existant)

### 4.4 Nouvelle cible `make sync-hub-host`

```makefile
sync-hub-host: ## Synchro IP du Hub (découverte auto, ou make sync-hub-host HUB_HOST=x.x.x.x)
ifeq ($(origin HUB_HOST),command line)
	@python3 ACTIONS/PYTHON/sync_hub_host.py --hub-host $(HUB_HOST)
else
	@python3 ACTIONS/PYTHON/sync_hub_host.py
endif
```

La directive `$(origin HUB_HOST)` distingue une variable passée en ligne de commande (`make sync-hub-host HUB_HOST=x.x.x.x` → `command line`) de celle issue du `include .env` (`file`). Ainsi :

- `make sync-hub-host` → découverte + prompt si échec.
- `make sync-hub-host HUB_HOST=192.168.1.200` → écriture directe, sans découverte (CI/scripts, override multi-serveur).

---

## 5. Comportement des cibles (tableaux)

### `sync-env` (via `sync_hub_host.py --quiet`)

| Situation | Action |
|---|---|
| Découverte OK, IP **différente** | Màj `HUB_HOST` + `🔄 HUB_HOST mis à jour: <ancien> → <nouveau>` |
| Découverte OK, IP **identique** | Silence total (cas nominal) |
| Découverte **échec** | Silence, on garde `HUB_HOST` courant. **Jamais** de prompt, **jamais** bloquant. |

→ `make up` / `make dev` / `make build` restent prévisibles, même si le Hub est arrêté.

### `make sync-hub-host` (mode interactif / override)

| Situation | Action |
|---|---|
| `make sync-hub-host HUB_HOST=x.x.x.x` | Écriture directe, découverte sautée |
| Découverte OK | Màj si changée + message |
| Découverte **échec** | Prompt interactif (saisie ou Entrée pour conserver, Ctrl+C pour annuler) |

---

## 6. Garde-fou multi-serveur (sans verrou explicite)

La découverte inclut **toujours l'ancien `HUB_HOST`** comme candidat #1. Conséquence auto-stable :

- **Multi-serveur nominal** (app sur serveur B, Hub sur serveur A, rien ne bouge) : le candidat #1 (IP du Hub distant) répond → IP retournée == `HUB_HOST` courant → **pas de changement**. Stable sans verrou.
- **Hub distant qui déménage** : candidat #1 échoue, candidats locaux (serveur B) ne joignent pas le Hub → découverte échoue → `sync-env` garde l'ancienne valeur (silence), `sync-hub-host` prompte. Cohérent avec « multi-serveur géré manuellement ».

L'utilisateur reste maître via `make sync-hub-host HUB_HOST=...` pour forcer. **Aucune variable de verrou à ajouter.**

---

## 7. Variables touchées / préservées

| Variable | Touchée ? | Raison |
|---|---|---|
| `HUB_HOST` | **Oui** (uniquement si IP découverte diffère) | Cœur de la feature. |
| `APP_HOST` | Non | Vide = résolu dynamiquement par `backend/config.py` + `backend/entrypoint.sh` (suit le serveur). Explicite = override préservé. |
| `HUB_INTERNAL_HOST` | Non | Vide = fallback vers `HUB_HOST` (déjà géré par `config.py`). |
| `HUB_API_PORT` | Non (lu seulement) | Utilisé pour construire l'URL de découverte. |

---

## 8. Surface de changement

| Fichier | Changement |
|---|---|
| `ACTIONS/PYTHON/sync_hub_host.py` | **Nouveau** script (découverte + CLI). |
| `ACTIONS/PYTHON/test_sync_hub_host.py` | **Nouveau** : tests pytest (mock `urllib`, `socket`). |
| `Makefile` | Cible `sync-hub-host` (nouvelle) ; `sync-env` appelle le script en `--quiet` en 1re étape ; `.PHONY` complété (audit). |
| `.env.example` | Commentaire sous `HUB_HOST` documentant la synchro auto + `sync-hub-host`. |
| `README.md` | Section « Changement d'IP du serveur » (procédure : `make sync-hub-host` sur chaque app, puis `make up`). |
| `CHANGELOG.md` | Entrée `## [2.11.0]` (feat). |
| `VERSION` | `2.10.0` → `2.11.0` (via la release gate `release-on-main` au push). |

### `.PHONY` corrigé (audit)

La ligne actuelle ne liste que 13 cibles sur ~25. Liste complète cible :

```
.PHONY: help sync-env sync-hub-host ssl dev up-dev build up down down-dev \
        restart restart-api restart-frontend logs logs-api logs-db \
        test test-cov test-docker test-docker-cov health health-detailed version \
        db-shell clean clean-all init ai-index bump-patch bump-minor bump-major \
        refresh-design-seed sync-hub-tooling sync-hub-tooling-check
```

---

## 9. Tests

Fichier `ACTIONS/PYTHON/test_sync_hub_host.py` (pytest). Couverture minimale :

- `discover_hub_host` : candidat qui répond (mock `urllib.request.urlopen` retourne `{"host": "1.2.3.4"}`) → retourne `"1.2.3.4"`.
- `discover_hub_host` : tous injoignables (mock lève `URLError`) → retourne `None`.
- `discover_hub_host` : 1er candidat échoue, 2e réussit → retourne l'IP du 2e.
- `get_local_ip` : mock `socket.socket` → retourne l'IP attendue ; exclut `172.x`.
- `set_env_var` : ne réécrit pas si valeur identique (retourne `False`, fichier inchangé).
- `main(["--quiet"])` avec Hub injoignable → exit 0, `.env` inchangé.
- `main(["--hub-host", "1.2.3.4"])` → écrit direct, découverte sautée.

Exécution : `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v` (ou intégration future dans `make test` si pertinent).

---

## 10. Considérations

### Performance

- Cas nominal (rien n'a changé) : **1 seul appel HTTP** au candidat #1, ~temps de réponse local (< 100 ms). Impact négligeable sur `make up`.
- Cas déménagement : jusqu'à 5 candidats × 1.5 s = ~7.5 s max avant de retomber sur le silence (`sync-env`) ou le prompt (`sync-hub-host`). Acceptable pour une action de reconfiguration.
- Le `.env` n'est réécrit que si la valeur change (préservation du timestamp).

### Sécurité

- L'endpoint `/api/config/hub-host` est **public** (pas d'auth) côté Hub — ne fuit que l'IP/hostname du Hub, déjà connue des apps enregistrées. Pas de credentials exposés.
- On stocke la valeur retournée par le Hub telle quelle (IP ou hostname). Pas d'injection possible (clé `HUB_HOST` fixe, valeur écrite via `set_env_var` qui ne fait aucune interpolation shell).

### Edge cases

- `HUB_HOST` vide dans le `.env` (auto-détection) : candidat #1 skip, on essaie `localhost` puis IP locale → l'app récupère l'IP locale du serveur. OK.
- Réponse `host` == hostname (pas une IP) : accepté tel quel (cohérent avec ce que le Hub considère comme son host).
- Plusieurs candidats répondent avec des IPs différentes : on prend le **premier** (priorité à `HUB_HOST` courant) → cohérence.
- `make sync-hub-host` lancé sans TTY (CI) sans `HUB_HOST=` explicite : la découverte est tentée ; si elle échoue, le prompt `input()` lèvera `EOFError`. À gérer : attraper `EOFError` → message d'erreur clair + exit non-zéro indiquant d'utiliser `HUB_HOST=`. (Détail d'implémentation à figer dans le plan.)

---

## 11. Release

- Bump `VERSION` : `2.10.0` → `2.11.0` (feat → minor).
- Entrée `CHANGELOG.md` sous `## [2.11.0] — <date du push>`.
- La procédure complète (bump + CHANGELOG + commit) est gérée par la **release gate** `release-on-main` au moment du push vers `main` du template.
- `.env.example` : profiter de l'occasion pour resynchroniser `APP_VERSION=2.8.0` (périmé) → le laisser se resynchroniser via `make sync-env` (qui lit `VERSION`) ; ne pas le durer manuellement.

---

## 12. Hors-scope (cycles ultérieurs)

- Propagation aux apps déjà déployées dans `APPS/` → skill `migrate-app-template`.
- Réutilisation du script `sync_hub_host.py` par `hubctl` pour propager l'IP à toutes les apps en une commande.
- Consommation du `hub_host` renvoyé par `POST /api/apps/register` (actuellement ignoré par `hub_client.py`) — piste d'auto-configuration à l'enregistrement.
- ~~Endpoint `/api/config/hub-host` : vérifier qu'il est bien exposé sans auth~~ → **confirmé** : aucun décorateur d'auth sur `@app.get("/api/config/hub-host")` (`HUB_base/hub/app/main.py` L.725), et l'endpoint voisin `/api/config/mode` documente explicitement « Endpoint public (pas d'auth) ». La requête de découverte peut donc être faite sans token.
