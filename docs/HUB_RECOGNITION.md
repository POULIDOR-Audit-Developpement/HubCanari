# Reconnaissance Hub — les mécanismes obligatoires du template

> Ce document décrit **tous les mécanismes** qu'une application issue de ce template
> doit mettre en œuvre pour être correctement reconnue par le Hub : apparition dans le
> catalogue, enregistrement au registre, déclaration des dépendances, remontée de
> version et mise à jour depuis le Hub.
> Pour le pas-à-pas opérationnel, voir les skills `app-dependencies` et `release-sync`.

## Vue d'ensemble

Cinq mécanismes, trois fichiers, deux acteurs non-app (le Hub et `hubctl`) :

| # | Mécanisme | Fichier / code | Endpoint Hub | Déclencheur | Si absent |
|---|---|---|---|---|---|
| 1 | Certificat d'app (catalogue + install) | `hub-app.yaml` | Sync catalogue « Apps GitHub » | Push GitHub + sync Hub | App invisible du catalogue, install/refus d'ajout (422) |
| 2 | Enregistrement au registre | Socle `hub_client.register()` | `POST /api/apps/register` | Boot (lifespan), boucle 15 s | Pas de SSO, pas de M2M, app inconnue du Hub |
| 3 | Dépendances inter-apps | `depends.yaml` | `POST /api/apps/dependencies` | Après chaque register réussi | Dashboard dépendances incomplet, `hubctl app install` n'installe pas les prérequis |
| 4 | Version exposée | `VERSION` + `/api/health` | Sondes Hub → app | Sondes santé Hub | Hub incapable de détecter qu'une mise à jour existe |
| 5 | Mise à jour depuis le Hub | repo git + `hubctl` | `POST /api/admin/system/update` | Action admin dans le Hub | App non administrable depuis le Hub |

```mermaid
flowchart LR
    subgraph REPO["Dépôt de l'app (GitHub)"]
        M["hub-app.yaml\n(certificat hub.poulidor/v1)"]
        D["depends.yaml\n(dépendances inter-apps)"]
        V["VERSION\n(source de vérité)"]
    end

    subgraph APP["Application (conteneur)"]
        HC["Socle hub_client\n(register, push deps, report_sync)"]
        H["GET /api/health\n+ /api/health/detailed"]
    end

    subgraph HUBS["Hub"]
        CAT["Catalogue Apps GitHub\n(github_catalog.py)"]
        REG["Registre des apps\n(apps.py)"]
        DEP["Table app_dependencies\n+ dashboard"]
        UPD["Centre de mises à jour\n(admin, proxy hubctl)"]
    end

    subgraph HOST["Hôte"]
        CTL["hubctl\ninstall / update"]
    end

    M -- "fetch raw + certification" --> CAT
    CAT -- "installer une app" --> CTL
    CTL -- "lit depends.yaml →\ninstalle les dépendances d'abord" --> D
    CTL -- "git pull / make build / up" --> APP
    HC -- "POST /api/apps/register\n(version incluse)" --> REG
    HC -- "POST /api/apps/dependencies" --> DEP
    V --> HC
    V --> H
    REG -- "sondes santé, compare\nversion courante vs GitHub" --> H
    UPD -- "hubctl update <slug>" --> CTL
```

---

## 1. `hub-app.yaml` — le certificat d'application (catalogue + install depuis le Hub)

C'est **le fichier qui permet à l'app d'être installée et déployée depuis le Hub** :
sans certificat valide, l'app n'apparaît pas dans le catalogue « Apps GitHub » et son
ajout au registre est refusé (422), sauf bypass admin explicite (loggué).

```yaml
apiVersion: hub.poulidor/v1      # strict : seule valeur acceptée
kind: HubApp                     # strict
metadata:
  name: Mon Application          # 1–100 caractères
  slug: mon-app                  # ^[a-z0-9-]+$ — le slug RÉEL au registre
  description: >-                # ≤ 300 caractères
    Template d'application avec authentification Hub
  # repository: https://github.com/ORG/mon-app.git   # optionnel, cross-checké
spec:
  type: business                 # business | infra | tool
  healthCheck: /api/health
```

| Consommateur | Où | Comportement |
|---|---|---|
| Hub — validateur | `HUB_base/hub/app/hub_app_manifest.py` | Tri-état : valide / invalide (`manifest_missing`, `invalid_yaml`, `schema_invalid`, `repo_mismatch`, `unverifiable`) / **inconnu** (réseau en panne ≠ décertification) |
| Hub — catalogue | `HUB_base/hub/app/routes/github_catalog.py` | Fetch du raw `hub-app.yaml` sur la branche par défaut ; re-validation live à l'ajout ; l'identité du manifeste est prioritaire |
| Hub — ajout d'app | `HUB_base/hub/app/routes/apps.py` | Certificat invalide → refus (422), sauf `bypass_manifest_check` admin |
| Template — fork | `ACTIONS/PYTHON/INITIALISE.py` (`update_hub_app_manifest`) | Personnalise `name`/`slug`/`description` ; kind `tool` → `spec.type: tool` |
| Tests de contrat | `backend/tests/test_hub_app_yaml.py` | Garantit la cohérence template ↔ INITIALISE |

**Règles :**
- Le fichier est personnalisé automatiquement par `INITIALISE.py` au fork — ne pas le
  supprimer ni renommer (`MANIFEST_FILENAME` est fixe).
- Renseigner `repository` après création du dépôt GitHub : il est cross-checké par le Hub.
- Les champs inconnus sont tolérés (`extra=allow`), les champs obligatoires non.

```mermaid
sequenceDiagram
    participant Dev as Dev (fork template)
    participant GH as GitHub
    participant Hub as Hub (catalogue)
    participant Ctl as hubctl
    participant App as App installée

    Dev->>Dev: INITIALISE.py personnalise hub-app.yaml
    Dev->>GH: push (hub-app.yaml à la racine)
    Hub->>GH: fetch raw hub-app.yaml (branche par défaut)
    Hub->>Hub: validation hub.poulidor/v1 → certification
    Hub->>Hub: app visible dans le catalogue « Apps GitHub »
    Dev->>Hub: « Installer » depuis le catalogue
    Hub->>Ctl: hubctl app install <slug>
    Ctl->>Ctl: lit depends.yaml → installe les dépendances d'abord
    Ctl->>App: clone, build, up, healthcheck
```

---

## 2. Enregistrement au registre du Hub (register)

Le socle (`create_app` / `hub_client`) enregistre l'app **automatiquement au boot**
(lifespan) et retente toutes les 15 s tant que l'enregistrement n'aboutit pas.

- **`POST /api/apps/register`** avec le payload :
  `slug`, `name`, `description`, `api_port` (requis), `frontend_port`,
  `frontend_https_port` (si HTTPS), `is_shared`, `custom_host` (= `APP_HOST`),
  **`version: APP_VERSION`** (lue du fichier `VERSION`).
- Auth : token service-account minté au préalable (`POST /api/auth/token`,
  `client_credentials`) ; header `X-Hub-Register-Idempotent: 1` — ré-enregistrer ne
  rotationne pas le secret (`secret_rotated: false`). Réponse 409 → récupération des
  credentials existantes.
- Credentials M2M persistées dans un fichier `0600` (3ᵉ ligne = version : une montée
  de version déclenche un ré-enregistrement complet).
- Hub **strict** : l'app est créée en `pending` et attend l'approbation admin
  (`POST /api/apps/{slug}/approve`) ; l'enregistrement exige le bootstrap token.
- Après un register réussi, le socle chaîne `_sync_state_to_hub()` :
  push des dépendances (§3) + `PUT /api/apps/me/shared`.

```mermaid
sequenceDiagram
    participant App as App (boot)
    participant Socle as Socle hub_client
    participant Hub as Hub (registre)

    App->>Socle: lifespan → register()
    Socle->>Hub: POST /api/auth/token (client_credentials)
    Hub-->>Socle: token service-account
    Socle->>Hub: POST /api/apps/register (slug, ports, version…)
    alt Hub strict
        Hub-->>Socle: 200 pending_approval=true
        Note over Hub: admin → POST /api/apps/{slug}/approve
    else accepté
        Hub-->>Socle: 200 {client_id, client_secret, secret_rotated}
    end
    Socle->>Socle: credentials → fichier 0600
    Socle->>Hub: _sync_state_to_hub() → push deps + is_shared
    Note over Socle: si non enregistré : retry toutes les 15 s
```

---

## 3. `depends.yaml` — dépendances inter-apps (+ `report_sync`)

Déclare les autres apps du parc dont dépend cette application. Le fichier est
**optionnel** ; livré avec `depends_on: []` dans le template.

```yaml
depends_on:
  - slug: mon-service        # mettre ici le slug RÉEL du registre (jamais un slug -ws d'atelier)
    note: "Contacts affichés dans les fiches (GET /api/contacts)"
```

**Règles :**
- Le slug est celui de **production**, exact (`^[a-z0-9-]+$`). La résolution par
  préfixe du socle ne retient que les candidats « `{base}-` » — vérifier le slug réel
  par discovery (`hub_client.discover_services()`).
- Pas d'auto-dépendance (refusée par le Hub).
- YAML cassé → l'app est traitée comme autonome (warning, jamais un crash).
- Le fichier voyage avec git **et** dans l'image : `Dockerfile.backend` fait
  `COPY depends.yaml /app/depends.yaml` (le socle le cherche dans `/app`, puis
  `backend/`, puis la racine).

**Flux :** après chaque register réussi, le socle pousse la déclaration
(`POST /api/apps/dependencies`, best-effort) → table `app_dependencies` → dashboard
dépendances du Hub (`GET /api/apps/dependencies`, admin). Chaque push **remplace**
toutes les lignes de l'app (la source de vérité est le fichier), mais préserve
`last_sync_at` des paires existantes.

**`report_sync` :** après chaque appel M2M réussi vers une app dépendue
(`call_discovered_service(...)` → 200), le socle envoie
**`POST /api/apps/sync-report`** `{"target": "<slug>"}` (best-effort) → met à jour
`last_sync_at` sur la paire. C'est au dev d'appeler `report_sync` après ses appels M2M.

Côté installation : `hubctl app install` lit aussi `depends.yaml` et installe les
dépendances **avant** l'app (résolution de l'URL git via le registre du Hub) ;
dépendance absente du registre → warning, l'app s'installe quand même.

```mermaid
sequenceDiagram
    participant A as App A (source)
    participant Socle as Socle hub_client (A)
    participant Hub as Hub
    participant B as App B (cible)

    A->>Socle: register OK
    Socle->>Hub: POST /api/apps/dependencies (depends.yaml, header X-Slug)
    Hub->>Hub: app_dependencies : remplace lignes de A, préserve last_sync_at

    A->>Socle: call_discovered_service("app-b", ...)
    Socle->>B: appel M2M authentifié
    B-->>Socle: 200 OK
    Socle->>Hub: POST /api/apps/sync-report {"target": "app-b"}
    Hub->>Hub: app_dependencies.last_sync_at = now
    Note over Socle,Hub: best-effort : jamais bloquant, jamais fatal
```

---

## 4. `VERSION` — remontée de la version

`VERSION` (racine) est la **source unique de vérité**, propagée par
`scripts/bump_version.py` vers `frontend/package.json`, `backend/main.py`,
`.env(.example)` et `docs/API.md` (skill `release-sync`).

Deux voies de remontée au Hub :
1. **Register** (voie principale) : `APP_VERSION` est inclus dans le payload
   `POST /api/apps/register`. Une montée de version détectée au boot déclenche un
   ré-enregistrement complet (rotation M2M).
2. **Sondes santé** (voie complémentaire) : `GET /api/health` et
   `GET /api/health/detailed` exposent `version`. Le Hub sonde ces chemins, calcule
   `current_version` et le compare à `latest_version` (releases/tags GitHub) — c'est ce
   qui alimente l'indicateur « mise à jour disponible ».

Pas de heartbeat app → Hub : la liveness passe par les sondes Hub → app.

---

## 5. Mise à jour depuis le Hub

Le Hub **ne pousse pas** dans l'app : la mise à jour est exécutée côté hôte par
`hubctl`, et le Hub en est le front administrateur.

- **`hubctl update <slug>`** : pré-check du repo → `make down` → `git pull` →
  `make build` → `up` → healthcheck → **rollback automatique** sur échec.
- **Centre de mises à jour** : service hôte `hubctl update --serve` (port 8778,
  token `X-Atelier-Token` ; `GET /update/status`, `POST /update/run`,
  `GET /update/job`).
- Le Hub proxifie en admin : `GET /api/admin/system/update-status`,
  `POST /api/admin/system/update`, `GET /api/admin/system/update-job`.

Pour être **updatable depuis le Hub**, une app doit donc : avoir un certificat
`hub-app.yaml` valide, un repo git à jour (branche par défaut), une `VERSION` bumpée
(et poussée), et des endpoints `/api/health` opérationnels.

```mermaid
sequenceDiagram
    participant Admin as Admin (UI Hub)
    participant Hub as Hub (proxy admin)
    participant Srv as hubctl update --serve (hôte :8778)
    participant App as App

    Admin->>Hub: POST /api/admin/system/update {slug}
    Hub->>Srv: POST /update/run (X-Atelier-Token)
    Srv->>App: make down → git pull → make build → up
    Srv->>App: healthcheck GET /api/health
    alt échec
        Srv->>App: rollback automatique
    else succès
        Srv-->>Hub: job OK
        Hub->>App: sonde /api/health → version courante
        Hub->>Hub: current_version vs latest_version (GitHub)
    end
```

---

## Checklist « être reconnu par le Hub »

De la fourche du template à la production :

1. [ ] `INITIALISE.py` exécuté → `hub-app.yaml` personnalisé (name/slug/type)
2. [ ] `repository` renseigné dans `hub-app.yaml` après création du dépôt GitHub
3. [ ] `depends.yaml` à jour (ou laissé à `depends_on: []`), slug **prod** exacts
4. [ ] `VERSION` bumpée via `scripts/bump_version.py` + `make sync-env`
5. [ ] Repo poussé sur GitHub (branche par défaut) → catalogue Hub
6. [ ] Boot de l'app → register → (Hub strict : approbation admin)
7. [ ] Appels M2M vers les dépendances suivis de `report_sync`
8. [ ] `/api/health` et `/api/health/detailed` répondent avec la bonne `version`

## Références croisées

| Document | Contenu |
|---|---|
| `.opencode/skills/app-dependencies/SKILL.md` | Référence opérationnelle depends.yaml + report_sync (syntaxe, anti-patterns, endpoints) |
| `.opencode/skills/release-sync/SKILL.md` | VERSION, bump_version.py, release |
| `HUBsocle/docs/REFERENCE-APP-FINE.md` | Contrat complet hub-client (register flock, credentials 0600, self-heal, parité Rust) |
| `HUB_base/hub/app/hub_app_manifest.py` | Validateur du certificat (tri-état, raisons d'échec) |
| `HUB_base/hub/app/routes/github_catalog.py` | Sync du catalogue « Apps GitHub » |
| `hubctl_src/hubctl_cli/actions.py` | `app install` (résolution dépendances) et `update <slug>` |
| `docs/REMOTE_APPS.md` | Topologie réseau et déploiement distant |
