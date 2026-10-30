# Spec — Template Phase 2 : exemplaire CSS-first (structure canonique, purge app.css, seed 0.3.0)

> **Date :** 2026-10-08 · **Statut :** design validé en chat (CSS-only retenu ; `Page.jsx` abandonné YAGNI ; suppression pure de DataTable validée)
> **Dépôt :** HUBapp_TEMPLATE_base · **Branche :** `feat/template-phase2-css-first` · **Version cible :** 2.30.0 (minor — restructure frontend + fix INITIALISE)
> **Contexte :** roadmap `POULIDOR/docs/plans/2026-10-07-hubcss-template-audit-roadmap.md` Phase 2, révisée CSS-only ; learnings du test e2e `lab-hubcss` ; HUBCSS 0.3.0 sur main (pointeur méta 0.72.2).

## 1. Problème

Le template ne démontre pas la structure de page canonique : pas de PageHeader, `app.css` duplique le DS (`.btn`, `.card`, `.role-badge`, `.empty-state` + alias legacy), `DataTable.jsx` est un monolithe de 410 lignes (dead code — importé nulle part), le seed HUBCSS embarqué est en 0.2.4 (sans les classes structurelles 0.3.0), et l'INITIALISE ne rebrande plus le Header (chaîne `<h1>🔐 Template App - Hub Auth</h1>` vs `<h1 className="app-title">` réel). Résultat : chaque app invente sa structure — le syndrome « page dans une page » documenté dans l'audit.

## 2. But & critères de succès

- [ ] Une page neuve copiée depuis les routes du template suit la structure canonique **sans CSS ad hoc** : `Header global > container > PageHeader > toolbar unique > hub-panel(content)`.
- [ ] `app.css` ne contient **plus aucune classe dupliquée du DS** (grep `.btn`/`.card`/`.role-badge`/`.empty-state`/`.category-badge` ≈ vide ; alias `--bg-*` supprimés).
- [ ] Le seed livré contient les classes structurelles HUBCSS 0.3.0 (`hub-page-header`, `hub-modal`, `hub-panel--padded`, tokens z).
- [ ] Une app créée via INITIALISE a son Header rebrandé (`app-title` = APP_NAME).
- [ ] `npm run build` frontend + `make test-docker` backend verts ; démos vérifiées navigateur (light/dark, desktop/mobile).

## 3. Non-goals

Paquet React DS dans les deps du template (décision utilisateur : CSS-only — le pattern `vendor/` du lab reste documenté comme option d'app) · composants DS React dans les pages template · refactor backend · migration des apps existantes (skill `migrate-app-template`, hors lot) · lot 2/3 HUBCSS (DataTable React, extraction Timeline-h, BEM, safelist).

## 4. Design

### 4.1 `components/PageHeader.jsx` (nouveau, CSS-first)

Composant React **sans dépendance DS** rendant la structure `hub-page-header` du spec HUBCSS 0.3.0 §4.2 (DOM identique — le CSS est le contrat) :

```jsx
<PageHeader
  title="Inventaire"        // obligatoire → <h1 class="hub-page-header-title">
  back={{ onClick, label }} // optionnel → <button class="hub-page-header-back" aria-label>
  badge={ReactNode}         // optionnel → <span class="hub-page-header-badge">
  version="2.30.0"          // optionnel, défaut APP_VERSION de config.js → <span class="hub-version-pill">v…</span>
  version={null}            // explicitement null → pas de pastille
  meta={ReactNode}          // optionnel → ligne .hub-page-header-meta (version en premier)
  actions={ReactNode}       // optionnel → <div class="hub-page-header-actions">
/>
```

- Rendu : `<header class="hub-page-header">` — structure identique au composant React DS (interchangeables : passer au paquet React plus tard = changer l'import, pas le markup).
- Composant pur, `createElement` interdit ici (le template frontend utilise JSX), aucune logique.
- Les 4 règles sont rappelées en commentaire d'en-tête du fichier (1 retour, 1 toolbar, modal ≠ page, pas de carte dans carte).

**Pas de `Page.jsx`** (décision design) : la composition `PageHeader > toolbar > panel` reste écrite dans chaque page — visible et copiable.

### 4.2 Routes démo réécrites (structure canonique)

| Fichier | Contenu |
|---|---|
| `routes/index.jsx` | PageHeader racine (title « Bienvenue », version APP_VERSION, meta compteurs items, actions : lien vers démo form) → toolbar unique (search `hub-input` filtrant la liste locale) → `hub-panel` + `hub-table` des items (`useApiQuery ['items']`) → `hub-empty-state` si vide/filtré à rien. **Sans garde auth** sur la structure, mais la page reste derrière LoginPrompt si non authentifié (comportement template conservé). |
| `routes/demo/form.jsx` | PageHeader (title « Démo TanStack Form », back) + `hub-panel--padded` contenant FormDemo migré `hub-*` (voir 4.3). |
| `routes/notFound.jsx` | `hub-empty-state` (icon `compass`, title « Page introuvable », action retour accueil via `hub-button`). |
| `components/ExampleList.jsx` (nouveau) | **Remplace DataTable.jsx** : démo de composition — toolbar (search + `hub-button` « Ajouter ») + `hub-table--striped` + `hub-empty-state` + `useApiMutation` (création/suppression item) + SkeletonText pendant le loading. ~120 lignes max, zéro auth, zéro style local. |
| `components/DataTable.jsx` | **Supprimé** (dead code : importé nulle part — vérifié par grep). |

Le seed des items démo (`/api/items`, backend template) reste le support des démos — backend inchangé.

### 4.3 Purge `app.css` — mapping des migrations

**Supprimé d'`app.css`** : `.btn` + `.btn-*`, `.card` + `.card-intro` + `.card-actions`, `.role-badge` + `.role-*`, `.empty-state` + enfants, `.category-badge`, alias `--bg-primary/--bg-secondary` (et leurs usages internes réécrits en `--hub-color-*`). **Restent** (socle non-DS) : `header*`, `app-*`, `container`, `message-*`, `token-display*`, `service-card` (styles spécifiques M2M conservés, amputés du box model hérité), `login-prompt`, `data-*` internes restants, styles MessageBanner/MessageArchive/LoginPrompt spécifiques.

**Mapping de migration JSX** (appliqué à tous les usages — inventaire complet au recon) :

| Classe template | Remplacement `hub-*` |
|---|---|
| `card` | `hub-panel hub-panel--padded` |
| `card-intro` | `hub-panel hub-panel--padded` + `<p class="hub-page-header-meta">`-style muted (ou simple `hub-alert` quand c'est une intro explicative) — au cas par cas, choix minimal |
| `card-actions` | `hub-toolbar` ou `div` flex gap (styles socle) |
| `btn` / `btn-secondary` / `btn-danger` | `hub-button` / `hub-button hub-button-secondary` / `hub-button hub-button--danger` |
| `role-badge role-admin/user/viewer` | `hub-badge` + variante (admin=`hub-badge--pill`, user=défaut, viewer=`hub-badge-success` — mapping simple documenté) |
| `empty-state` (+`-icon/-title/-description`) | `hub-empty-state` (+`-icon/-title/-description`) |
| `category-badge` | `hub-badge` |

**Fichiers migrés** (inventaire recon) : `LoginPrompt.jsx`, `TokenCard.jsx`, `UserCard.jsx`, `M2MTests.jsx`, `EndpointTests.jsx`, `FormDemo.jsx`, `routes/notFound.jsx`, `routes/index.jsx`, `routes/demo/form.jsx`. Le box-model propre à chaque composante (ex. `.m2m-status-card`) reste dans `app.css` amputé de ce que `hub-panel--padded` apporte déjà.

### 4.4 Seed HUBCSS 0.3.0

`make refresh-design-seed` (défaut `HUBCSS_DIR=../HUBCSS` = main 0.3.0) → commit du seed (`frontend/public/design-system/current/`). Vérif : `grep hub-page-header` présent dans le seed.

### 4.5 Fix INITIALISE (rebranding Header)

`ACTIONS/PYTHON/INITIALISE.py :: update_frontend_header` : le remplacement littéral `<h1>🔐 Template App - Hub Auth</h1>` ne matche plus le `<h1 className="app-title">` réel. Fix : remplacer par une regex robuste sur le bloc `<h1 …>…</h1>` (préserve `className`, remplace le texte interne par `🔐 {APP_NAME}`), + `update_file` doit **échouer bruyamment** (retour False → message visible) si le pattern ne matche pas — un rebranding silencieusement raté ne doit plus être possible. Test : le fixture de test INITIALISE (s'il existe) ou vérification manuelle documentée.

### 4.6 Doc recette

`frontend/README.md` (nouveau) : recette canonique (`Header global > container > PageHeader > toolbar unique > panel`) + 4 règles + matrice de consommation :

| Besoin | Chemin |
|---|---|
| Structure + styles (template & apps) | seed CSS `hub-*` (défaut, zéro dep) |
| Composants React DS (StatCard, Modal…) | option app : tarball `npm pack` → `vendor/` + `file:` dep (pattern lab-hubcss) + `setIconSpriteHref('/design-system/current/icons/lucide.svg')` ; Dockerfiles : `COPY frontend/vendor/ ./vendor/` avant `npm install` |
| Registre npm privé | Verdaccio (`HUBCSS/docs/VERDACCIO.md`) pour builds serveur air-gapped |

+ gotcha Docker dev : après changement de deps dans l'image/volume, `up -V` renouvelle le volume anonyme `node_modules`.

## 5. Fichiers touchés

| Fichier | Action |
|---|---|
| `frontend/src/components/PageHeader.jsx` | créer |
| `frontend/src/components/ExampleList.jsx` | créer |
| `frontend/src/components/DataTable.jsx` | supprimer |
| `frontend/src/routes/index.jsx`, `routes/demo/form.jsx`, `routes/notFound.jsx` | réécrire (structure canonique) |
| `frontend/src/components/{LoginPrompt,TokenCard,UserCard,M2MTests,EndpointTests,demo/FormDemo}.jsx` | migrer `hub-*` |
| `frontend/src/styles/app.css` | purge + réécriture usages internes `--bg-*` |
| `frontend/public/design-system/current/` | seed 0.3.0 |
| `frontend/README.md` | créer (recette) |
| `ACTIONS/PYTHON/INITIALISE.py` | fix update_frontend_header |
| `CHANGELOG.md`, `VERSION` (+ dérivés bump) | release 2.30.0 |

## 6. Vérification & release

1. `npm run build` frontend (worktree) + `make test-docker` (backend non touché mais garde-fou merge).
2. Review navigateur des 3 routes : light/dark, desktop/mobile, états loading/empty/error d'ExampleList.
3. **Test e2e final** : créer une app fraîche (`create_app.sh` + INITIALISE) depuis le template modifié → vérifier Header rebrandé + structure canonique fonctionnelle d'emblée.
4. Release : bump **minor 2.30.0** (`scripts/bump_version.py minor` + CHANGELOG pré-pendu + `--check`), merge sous lock, pointeur méta-repo (0.72.4).

## 7. Risques & mitigations

| Risque | Mitigation |
|---|---|
| Purge app.css casse un style oublié | Inventaire recon exhaustif (§4.3) + review navigateur des démos + grep final de contrôle |
| Le h1 Header change encore → INITIALise re-casse | Fix regex + échec bruyant (§4.5) |
| Conflit avec l'agent `logs-horodates-hub` (backend) | Fichiers disjoints (frontend/ vs backend logging) ; merges sérialisés sous lock |
| Seed 0.3.0 casse les styles socle existants | Seed = additionnel (0.3.0 n'a rien retiré) ; démos reviewées |
