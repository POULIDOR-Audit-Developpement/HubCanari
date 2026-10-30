# Changelog - Canary Socle

Historique des modifications de l'application.

Format basé sur [Keep a Changelog](https://keepachangelog.com/fr/1.0.0/),
et ce projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

---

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
