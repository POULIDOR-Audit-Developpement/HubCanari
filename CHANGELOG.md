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
