# Template Phase 2 — exemplaire CSS-first : Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Faire du template l'exemple à copier : structure canonique (`Header global > container > PageHeader > toolbar unique > hub-panel`), purge de la duplication DS dans `app.css`, seed HUBCSS 0.3.0, fix du rebranding INITIALISE, doc recette.

**Architecture:** Consommation CSS-first (aucune dep npm DS — décision utilisateur) : un composant `PageHeader.jsx` JSX rendant le markup `hub-page-header` du DS 0.3.0, pages démo réécrites en composition visible, `app.css` réduit au socle non-DS, seed commité, `INITIALISE.py` rendu bruyant sur rebranding raté.

**Tech Stack:** React 18 + Vite 5 (JSX, TanStack Query v5 `useApiQuery/useApiMutation`), CSS HUBCSS 0.3.0 via seed statique, Python 3 (INITIALISE, stdlib).

**Spec:** `docs/superpowers/specs/2026-10-08-template-phase2-css-first-design.md` (le plan argumente depuis le spec — lire les deux).

## Global Constraints

- **CSS-only** : aucune dépendance npm DS ajoutée au template ; aucune import du paquet `@poutchouli/design-system` dans `frontend/src`.
- `app.css` après purge : socle non-DS uniquement (`header*`, `app-*`, `container`, `message-*`, `token-display*`, `service-card`, `login-prompt`, styles MessageBanner/Archive) ; tout style restant référence les tokens `--hub-*` (zéro alias `--bg-*`).
- Structure canonique obligatoire dans chaque page : `PageHeader` (un seul) → **une** toolbar → un `hub-panel` de contenu. Le h1 de page vient du PageHeader — jamais doublé.
- JSX autorisé (frontend template) ; composants purs sans logique métier dans PageHeader/ExampleList hors démo CRUD minimale.
- API items : `GET /api/items` paginé (`PaginatedResponse`), toujours inclus dans le backend — ne pas toucher au backend.
- Discipline : `git status` réflexe avant chaque build/test, staging ciblé, 1 commit par tâche.
- Release (au merge, hors plan) : bump **minor 2.30.0** + CHANGELOG + `--check`, merge sous lock, pointeur méta-repo.

## Review Focus

1. **Régression visuelle des composants socle migrés** (M2MTests, EndpointTests, TokenCard, UserCard, LoginPrompt) : le mapping `.card → hub-panel--padded` doit conserver lisibilité et espacements — vérifié navigateur par le contrôleur après Task 2.
2. **Page d'accueil non authentifiée** : LoginPrompt migré doit rester propre et la page ne doit PAS appeler l'API items avant authentification (garde conservé).
3. **Dark mode** des 3 routes réécrites + composants migrés — vérifié navigateur par le contrôleur.
4. **Pagination ExampleList** : `GET /api/items` est paginé — la démo doit gérer page/pageSize sans casser la toolbar unique (pas de pagination UI secondaire invented : boutons ‹ › suffisent).
5. **INITIALISE sur app fraîche** : h1 rebrandé (`app-title` = APP_NAME) + aucun autre remplacement cassé — test e2e contrôleur après review finale (création app fraîche).

---

### Task 1: Seed HUBCSS 0.3.0 + composant PageHeader.jsx

**Files:**
- Modify: `frontend/public/design-system/current/**` (via make)
- Create: `frontend/src/components/PageHeader.jsx`

**Interfaces:**
- Produces: `PageHeader({ title, back?, badge?, version = APP_VERSION, meta?, actions? }) => JSX` (consumé par Task 3). `version={null}` désactive la pastille. Dépendances : zéro (JSX + `APP_VERSION` de `../config`).

- [ ] **Step 1: Rafraîchir le seed** — `make refresh-design-seed` (défaut `HUBCSS_DIR=../HUBCSS` = main 0.3.0). Vérifier : `grep -c hub-page-header frontend/public/design-system/current/global.css` ≥ 1 occurrence (fichier minifié) et `grep -o hub-modal-fade-in | wc -l` = 2.

- [ ] **Step 2: Créer `frontend/src/components/PageHeader.jsx`** — JSX rendant exactement le DOM du spec DS §4.2 : `header.hub-page-header` > [`button.hub-page-header-back` si `back`] + `div.hub-page-header-heading` > [`div.hub-page-header-titlerow` > `h1.hub-page-header-title` (title) + badge?] + [`div.hub-page-header-meta` > (`span.hub-version-pill` `v{version}` si version truthy) + meta?] + [`div.hub-page-header-actions` si actions]. Commentaire d'en-tête : les 4 règles (1 retour, 1 toolbar, modal ≠ page, pas de carte dans carte). Composant pur.

- [ ] **Step 3: Vérifier**

Run: `cd frontend && npm run build`
Expected: exit 0.

- [ ] **Step 4: Commit**

```bash
git add frontend/public/design-system/current frontend/src/components/PageHeader.jsx
git commit -m "feat(front): PageHeader CSS-first + seed HUBCSS 0.3.0"
```

---

### Task 2: Purge app.css + migration des composants socle

**Files:**
- Modify: `frontend/src/styles/app.css` (purge : `.btn`* l.107-171, `.card`/`.card h2` l.173-181, `.role-badge`* l.215-228, `.empty-state`* l.495-502, `.category-badge` l.704-716, `.card-intro` l.1319, `.card-actions` l.1325, alias `--bg-*` l.5-6 ; réécrire usages internes `var(--bg-*)` l.69/174/238/285 en `var(--hub-color-*)`)
- Modify: `frontend/src/components/LoginPrompt.jsx`, `TokenCard.jsx`, `UserCard.jsx`, `M2MTests.jsx`, `EndpointTests.jsx`, `demo/FormDemo.jsx`

**Interfaces:**
- Consumes: classes DS du seed (Task 1).
- Produces: composants socle 100 % `hub-*` + socle CSS — prérequis des routes Task 3.

- [ ] **Step 1: Purger `app.css`** — supprimer les blocs listés ci-dessus + les alias `--bg-*` (réécrire leurs 4 usages internes en tokens). Ne toucher à AUCUN autre bloc (socle préservé : `header*`, `app-*`, `container`, `message-*`, `token-display*`, `service-card`, `login-prompt`, MessageBanner/Archive).

- [ ] **Step 2: Migrer les 6 composants** selon le mapping du spec §4.3 : `card` → `hub-panel hub-panel--padded` · `card-intro` → `hub-panel--padded` (muted, choix minimal par cas) · `card-actions` → flex gap socle · `btn`/`btn btn-primary` → `hub-button` · `btn btn-secondary` → `hub-button hub-button-secondary` · `btn btn-danger` → `hub-button hub-button--danger` · `btn btn-small` → `hub-button hub-button--sm` · `role-badge role-X` → `hub-badge` (admin → `hub-badge--pill`, user → défaut, viewer → `hub-badge-success`) · `empty-state`* → `hub-empty-state`* · `category-badge` → `hub-badge`. Les styles spécifiques restants (`.m2m-status-card`, `.service-card`, `.login-prompt`…) restent dans app.css amputés du box-model désormais fourni par `hub-panel--padded`.

- [ ] **Step 3: Grep de contrôle**

Run: `grep -rn 'className="[^"]*\b(btn \|btn"\|btn-\|card"\|card \|card-intro\|card-actions\|role-badge\|empty-state\|category-badge)' frontend/src --include="*.jsx"` et `grep -n "bg-primary\|bg-secondary\|^\.btn\|^\.card\|^\.role-badge\|^\.empty-state\|^\.category-badge" frontend/src/styles/app.css`
Expected: aucune occurrence (hors faux positifs documentés dans le rapport, ex. classes socle à préfixes distincts).

- [ ] **Step 4: Vérifier**

Run: `cd frontend && npm run build`
Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/styles/app.css frontend/src/components/LoginPrompt.jsx frontend/src/components/TokenCard.jsx frontend/src/components/UserCard.jsx frontend/src/components/M2MTests.jsx frontend/src/components/EndpointTests.jsx frontend/src/components/demo/FormDemo.jsx
git commit -m "refactor(front): purge app.css (duplication DS) — composants socle migrés hub-*"
```

---

### Task 3: Routes canoniques + ExampleList + suppression DataTable

**Files:**
- Create: `frontend/src/components/ExampleList.jsx`
- Modify: `frontend/src/routes/index.jsx`, `frontend/src/routes/demo/form.jsx`, `frontend/src/routes/notFound.jsx`
- Delete: `frontend/src/components/DataTable.jsx`

**Interfaces:**
- Consumes: `PageHeader` (Task 1), classes `hub-*` (Task 1 seed), hooks `useApiQuery({ queryKey, endpoint, params, auth })` / `useApiMutation({ ... })` existants, API `GET /api/items` (paginé `PaginatedResponse`, toujours incluse).
- Produces: routes démo = la référence copiable.

- [ ] **Step 1: Créer `ExampleList.jsx`** (~120 lignes max) — `useApiQuery({ queryKey: ['items', page], endpoint: '/api/items', params: { page, page_size: 5 } })` + `useApiMutation` (création via POST + suppression via DELETE, invalidation `['items']`). Structure : `PageHeader` reçoit title/meta/actions de la page (le composant liste rend uniquement toolbar + table) : `div.hub-toolbar` (search `hub-input` filtrant localement + `hub-button` « Ajouter » ouvrant un mini-formulaire inline `hub-input`) + `table.hub-table--striped` + pagination ‹ › minimal + `SkeletonText` en loading + `hub-empty-state` si vide.

- [ ] **Step 2: Réécrire `routes/index.jsx`** — si non authentifié : `<LoginPrompt />` (conservé). Sinon : `PageHeader` (title accueil, version défaut, meta « {total} éléments · structure canonique », actions : `hub-button` lien vers `/demo/form`) + `<ExampleList />`. Rien d'autre.

- [ ] **Step 3: Réécrire `routes/demo/form.jsx`** — `PageHeader` (title « Démo TanStack Form », `back={{ onClick: () => window.history.back() }}`) + `hub-panel hub-panel--padded` contenant FormDemo (déjà migré hub-* en Task 2).

- [ ] **Step 4: Réécrire `routes/notFound.jsx`** — `div.hub-empty-state` (+`-icon` icône lucide via `hub-icon` et sprite `/design-system/current/icons/lucide.svg`, `-title` « Page introuvable », `-description`) + `hub-button` retour accueil. CSS-first (pas d'import DS React).

- [ ] **Step 5: Supprimer `components/DataTable.jsx`** — vérifier d'abord : `grep -rln "DataTable" frontend/src` ne retourne que le fichier lui-même.

- [ ] **Step 6: Vérifier**

Run: `cd frontend && npm run build`
Expected: exit 0 ; `grep -rln DataTable frontend/src` vide.

- [ ] **Step 7: Commit**

```bash
git add -A frontend/src
git commit -m "feat(front): routes canoniques (PageHeader > toolbar > panel) + ExampleList — DataTable monolithe supprimé"
```

---

### Task 4: Fix INITIALISE — rebranding bruyant

**Files:**
- Modify: `ACTIONS/PYTHON/INITIALISE.py` (`update_file` l.512, `update_frontend_header` l.667-672)

**Interfaces:**
- Produces: `update_file(filepath, replacements, description) -> bool` — **False + message ❌ si aucun remplacement n'a matché** ; `update_frontend_header` — remplace le texte interne du bloc `<h1 …>…</h1>` par `🔐 {APP_NAME}` quelle que soit la structure d'attributs.

- [ ] **Step 1: Rendre `update_file` bruyant** — après la boucle `content.replace`, si `content == original_content` : print `❌ Aucun motif trouvé dans {filepath.name} — rebranding/migration raté` + `return False` (sinon comportement actuel conservé : diff écrit + ✓).

- [ ] **Step 2: Corriger `update_frontend_header`** — remplacer le littéral par une substitution regex préservant les attributs : `re.sub(r'(<h1\b[^>]*>)[^<]*(</h1>)', rf'\1🔐 {config["APP_NAME"]}\2', content)` (import `re` déjà présent ou à ajouter) — retourner le booléen du succès effectif.

- [ ] **Step 3: Auto-test de la fonction (script jetable, NON commité)** — écrire un Header.jsx factice dans /tmp, appeler `update_frontend_header` dessus, asserter que le h1 contient `🔐 {APP_NAME}` et que `className="app-title"` est préservé ; puis un cas négatif (fichier sans h1 → False + ❌). Exécuter : exit 0.

- [ ] **Step 4: Commit**

```bash
git add ACTIONS/PYTHON/INITIALISE.py
git commit -m "fix(init): rebranding Header bruyant — regex h1 robuste + échec explicite si motif absent"
```

---

### Task 5: Doc recette — frontend/README.md

**Files:**
- Create: `frontend/README.md`

- [ ] **Step 1: Rédiger** — recette canonique (schéma DOM) + 4 règles (1 retour, 1 toolbar, modal ≠ page, pas de carte dans carte) + mapping classes socle→hub-* + **matrice de consommation** (seed CSS = défaut ; paquet React = option app avec pattern `vendor/` du lab : `npm pack` → `file:` dep + `setIconSpriteHref('/design-system/current/icons/lucide.svg')` + `COPY frontend/vendor/ ./vendor/` dans les Dockerfiles ; Verdaccio pour air-gapped) + gotcha `up -V` (volume anonyme node_modules) + lien `HUBCSS/docs/HOW2USE.md`.

- [ ] **Step 2: Commit**

```bash
git add frontend/README.md
git commit -m "docs(front): recette de page canonique + matrice de consommation HUBCSS"
```

---

### Task 6: Vérification finale de branche

- [ ] **Step 1: Build frontend** — `cd frontend && npm run build` → exit 0.
- [ ] **Step 2: Backend garde-fou** — `make test-docker` → vert (backend non touché ; détection de toute pollution accidentelle).
- [ ] **Step 3: Grep final** — les contrôles des Steps 3 (Task 2) et 5 (Task 3) repassés : vides.

Puis : review navigateur contrôleur (3 routes, light/dark, desktop/mobile — Review Focus 1-4) + e2e app fraîche (Review Focus 5), review finale de branche, release 2.30.0 + pointeur méta — hors plan (procédures dédiées).
