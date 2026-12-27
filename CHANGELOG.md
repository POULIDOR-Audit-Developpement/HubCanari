## [0.6.5] - 27 décembre 2026

### ⚡ Migration socle 2.54.4 — sonde stockage dans la canari

- Pin socle migré à **2.54.4** (`.env.example` : 2.45.1 → 2.54.4 ; le `.env`
  vivant est réaligné par `sync-env` au socle local, désormais identique).
  La canari fait tourner le socle courant : la **sonde stockage** (2.54.0+)
  est incluse — `/api/health` expose la section `storage` et répond 503
  `degraded` sur stockage dégradé (contrat §5 de la note de conception
  résilience UID/données).
- Rôle : cible du **contrat croisé Python↔Rust** (`make test-contract`,
  port 46900) — §4.3 du handover. Aucun changement applicatif propre.

## [0.6.4] - 18 décembre 2026

### 🔗 sync hub-mcp 0.17.0 durci

- `hub_mcp/` resynchronisé depuis hub-mcp 0.17.0 (release publique,
  durcissement profiles) via `make sync-hub-tooling` (`HUB_MCP_SRC`
  explicite). Bump patch de traçabilité — aucun changement applicatif.

## [0.6.3] - 10 décembre 2026

### Changed

- Cible de recette livraison 5 : mise à jour via le centre (timings par
  étape) puis retour arrière par la CLI `hubctl rollback` (ruling L5).

## [0.6.2] - 9 décembre 2026

### Changed

- Cible de recette livraison 4 : mise à jour via le centre, puis retour manuel
  avec vérification de la base (table de contrôle).

## [0.5.0] - 4 décembre 2026

### Changed

- Montée socle 2.42.1 → 2.45.1 (rebuild sur poulidor/socle-api:2.45.1) : SSE ciblé par
  user_id + déconnexion forcée effective (socle 2.43.1), suppression du refresh token
  global + mémoïsation AuthContext (2.43.0), fix M2M deadlock post-approbation (2.44.0).

## [0.4.0] - 29 novembre 2026

### ✨ Shell frontend complet — Header version/dark mode/déconnexion

- `App.jsx` : Header socle (`components/Header.jsx`) en premier enfant de
  `.hub-shell` — badge version, statut Hub, dark mode persisté
  (`data-theme` + localStorage), Connexion/Déconnexion ; MessageArchive
  en flottant aux côtés de MessageBanner (SSE). Contenu existant (onglets
  Items/Validation, CRUD items) inchangé, enveloppé dans `hub-container`.
- `main.jsx` : import du contrat CSS des composants socle
  (`@poulidor/hub-socle/styles.css`, §5.7) avant le CSS applicatif.
- `styles/index.css` : barre du header global app-side (hors périmètre
  HUBCSS) + `.loading` — tokens `--hub-*` uniquement.
- Parité avec HUBapp_TEMPLATE_base (routes/root.jsx) et le gabarit
  INITIALISE.py 2.42.0. Vérifié : vite build OK, 66 tests backend passés.
## [0.3.0] - 29 novembre 2026

### ✨ Montée socle 2.41.0

- **Socle 2.36.1 → 2.41.0** : `APP_SOCLE_VERSION` aligné (`.env.example`), image
  `poulidor/socle-api:2.41.0`, rebuild backend + frontend.
- Apports socle : backoff d'enregistrement Hub + log 401 unique (2.41.0) ; builds apt
  silencieux DEBIAN_FRONTEND (2.40.3) ; registry multi-instances parité Rust/Python,
  register idempotent (2.40.0) ; `styles.css` livré avec le socle (2.39.0) ; header app
  paramétrable `appName` (2.38.0) ; fix cert_sync — diagnostic ssl non inscriptible (2.37.2).

---

## [0.2.4] - 15 novembre 2026

### 🐛 Migration socle 2.35.1 → 2.36.1

- `APP_SOCLE_VERSION` 2.35.1 → **2.36.1** (image `poulidor/socle-api:2.36.1`) :
  - **register M2M authentifié** (introduit en 2.35.2) — fin du register
    legacy anonyme refusé par le Hub en mode enforced ;
  - **claims JWT `tags` / `tags_primary`** exposés par le socle
    (`TokenPayload` + `get_current_user_tags`) — prérequis des
    préférences utilisateur du portail (secteurs gérés + principal).

---
## [0.2.3] - 12 novembre 2026

### 🐛 Sync template 2.35.10 — détection socle via compose + hint `make update-env`

- **`scripts/sync_socle_version.py`** : version template 2.35.8+ — détection de la
  liaison socle par le compose (`compose_requires_socle()`) et non plus la seule
  clé `APP_SOCLE_VERSION` du `.env` : clé ajoutée automatiquement à l'alignement
  pour une app héritée pré-socle (incident station 2026-11-11).
- **`docker-compose.yml`** : hint `${APP_SOCLE_VERSION:?}` → `make update-env`
  (fusion, crée les clés manquantes) au lieu de `make sync-env` (trompeur).
- **`backend/tests/test_sync_socle_version.py`** : ajouté/aligné (5 tests verts) ;
  `Dockerfile.backend` : `COPY scripts/ /app/scripts/` (parité test/image) ;
  `.env.example` : commentaire socle enrichi, pin conservé.

## [0.2.2] - 11 novembre 2026

### ⚡ Declaratif : depends.yaml cible `telephonie` → `telephonie-api`

- Le check M2M runtime résolvait déjà correctement (`telephonie-api` via la
  découverte), mais la déclaration `depends.yaml` poussait un slug inexistant
  au registre — le dashboard Hub l'affichait « hors registre ». Alignement
  slugs du 11/11/2026 ; au register suivant, la ligne `app_dependencies`
  canary-socle → telephonie-api remplace l'ancienne.

## [0.2.1] - 11 novembre 2026

### 🔒 Access logs sans query string (I1 — JWT SSO)

- `log_format noquery` sur les serveurs nginx : aucun query string loggé
  (`$request_method $uri $server_protocol`) — les tokens SSO
  (`?token=…&refresh_token=…`, renvoyés par le Hub sur le chemin d'origine
  du login) ne finissent plus dans les logs persistants du conteneur.
- `.env.example` : `HTTPS_ENABLED=true` + `IS_SHARED=true` (défauts parc,
  n'affecte pas les `.env` déployés).
- Trade-off : les routes SPA apparaissent comme `/index.html` (URI interne
  après fallback try_files). Logs backend inchangés (masquage `token=`
  actif côté socle). Motif : ticket I1 — review migration ia-admin 0.26.0,
  fix de référence ia-admin 0.26.2.

# Changelog - Canary Socle

Historique des modifications de l'application.

Format basé sur [Keep a Changelog](https://keepachangelog.com/fr/1.0.0/),
et ce projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

---

## [0.2.0] - 31 octobre 2026

### ✨ Validation exhaustive des fonctionnalités Hub (8 nouveaux checks, 13→20)

- **`backup_hub`** (full/critical) : sauvegarde stockée sur le Hub —
  `sync-to-hub` → liste Hub → `sync-from-hub` → intégrité. **A détecté le bug
  socle 2.29.2** (form vs JSON sur le restore).
- **`messages_lifecycle`** (full/critical) : envoi M2M (priorité warning) →
  badge non-lus → liste → read receipt → badge décrémenté (token du
  destinataire).
- **`oidc_full`** (full/critical) : login form → cookie `hub_oidc_session` →
  authorize 302 + code → token exchange (secret client) → userinfo
  (Bearer OIDC_ACCESS).
- **`hub_health_view`** (safe/critical) : l'app apparaît `online` dans
  `GET /api/apps/health` du Hub (sonde HTTP du Hub).
- **`file_transfert`** (full/warn) : socle hub_transfert opt-in — warn
  documenté tant que `file-transfert` n'est pas au banc.
- **`registry_advanced`** (safe/warn) : groupe d'apps + catégorie posés et
  relus (PATCH registre).
- **`audit_trail`** (safe/warn) : actions du canari tracées dans l'audit Hub
  (`approve_app`/`replace_app`).
- **`user_profiles`** (full/warn) : profil viewer → apply à `banc-test` →
  rôle visible dans `GET /api/auth/me`.
- Settings extra : `VALIDATION_OIDC_USERNAME/PASSWORD/CLIENT_SECRET`,
  `VALIDATION_TEST_USER_PASSWORD` (profil full, banc uniquement).
- Socle pin : 2.29.0 → **2.29.2** (fix sync-from-hub JSON).
- Banc : client OIDC créé AVANT le boot (secret injecté dans l'env), re-push
  des dépendances après approval (FORCE_REPLACE les efface), parité image
  assertée.

### 🐛 Fixes revue

- outbox : statuts réels du worker (`delivered`/`failed`), fail-fast,
  budgets par check (`check_timeout`).
- `hub_request` (JWT user admin) pour les endpoints admin/user — le M2M y
  est refusé.

## [0.1.0] - 30 octobre 2026

### ⚡ Création

- App fine générée par INITIALISE v2 — socle 2.29.0
  (pattern canari, cf. HUBsocle/docs/REFERENCE-APP-FINE.md).
- CRUD `/api/items` : `require_role("user")`, filtrage owner, commits
  explicites en fin de handler d'écriture (socle 2.22.5).
- Garde métier `ITEMS_MAX_NAME_LENGTH` via `register_settings_extra` (-> 422).
- Tests backend : 7 tests dont le test 2-sessions (visibilité commit explicite).

### ✨ Module validation du socle

- **12 checks** (`backend/validation/checks/`) exerçant chaque mécanisme en
  conditions réelles : registration, auth_jwt (crypto RSA via JWKS Hub,
  cascade mémoire→disque), socle_parity (image == .env == health),
  m2m_discovery, m2m_call (pair paramétrable `M2M_PEER_SLUG`), cert_sync
  (PKI locale + fraîcheur), sso_flow (discovery OIDC + flow authorize),
  sse_stream (consommation `/api/events/stream` + reconnexion, token USER),
  notifications (envoi M2M → user de test), backup_restore (round-trip
  estimate→backup→download→restore upsert), outbox (enqueue garanti →
  remise worker), hubsync_events (émission événement métier).
- Endpoints `POST /api/validation/run?profile=safe|full` + `GET
  /api/validation/report` (rôle admin ; `full` refusé 403 hors banc via
  `VALIDATION_ALLOW_FULL`) ; rapport JSON canonique (runner séquentiel,
  timeout par check, override `check_timeout`).
- `depends.yaml` dès la création (poussé au Hub au register).
- Frontend : page « Validation socle » (run + tableau rapport, tokens
  HUBCSS, zéro animation).

### 🧪 Banc E2E (`scripts/banc/`)

- Hub de test isolé : projet `pouly-banc`, ports 18000/18080, sous-réseaux
  dédiés (10.98/16 hub, 10.50.60/24 app), clés Fernet éphémères, slug
  `canary-socle-banc` — jamais les noms/ports prod.
- Orchestration : boot hub/app → création user `banc-test` → approval +
  assignation admin → client OIDC → restart api (tick cert_sync post-approval)
  → `run?profile=full` → parité paquet DANS l'image (docker exec) → présence
  dans le graphe de dépendances Hub → rapport JSON (`/tmp/opencode/banc_canary/`)
  + markdown, exit code CI (fail critical ⇒ 1).
- E2E verte : 9 pass · 0 fail · 3 warn (warns attendus sans
  `--with-telephonie`, cf. banc telephonie).
