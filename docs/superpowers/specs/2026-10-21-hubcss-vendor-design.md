# Design — Vendor HUBCSS officiel + correctifs scaffold

**Date** : 2026-10-21
**Statut** : Spec approuvée en revanche de chat (brainstorming), en attente de plan
**Dépôts impactés** : `HUBapp_TEMPLATE_base` (code), `HUBCSS` (doc uniquement)

## 1. Contexte et problème

Les applications scaffoldées depuis le checkout principal (`create_app.sh` →
copie rsync du submodule `HUBapp_TEMPLATE_base`, template v2.31.0) présentaient
dès le premier lancement des symptômes de « vieux template » : clics sans
effet, page d'accueil en erreur, impression générale de périmé.

Investigation (systematic-debugging, session du 20-21/10/2026) — la fraîcheur
du template est **exclue** : le pipeline copie bien le submodule à jour. Les
causes racine confirmées sont :

1. **Incohérence `INITIALISE --clean` (cause des « clics morts »)** : le
   nettoyage supprime les routes backend `/api/items`
   (`_clean_demo_routes` + `_clean_main`) mais la page d'accueil canonique
   frontend (`routes/index.jsx` → `ExampleList.jsx`) continue de les appeler.
   Résultat en prod : 404, boutons sans effet. En dev (`make dev`) : MSW
   maquille le trou avec un store mémoire réinitialisé à chaque reload —
   même symptôme, plus déroutant.
2. **`sync_socle_version.py` trop strict (blocage boot)** : branché sur
   `make dev/build/up` via `sync-env`, il sort en erreur 1 dès que l'image
   `poulidor/socle-api:<V>` est absente de la station — **même pour les apps
   qui n'utilisent pas le socle** (aucune clé `APP_SOCLE_VERSION` dans leur
   `.env`).
3. **`App.jsx` mort** : `_clean_app_jsx` écrit un `frontend/src/App.jsx`
   contenant le vieux squelette pré-router, fichier non référencé
   (`main.jsx` n'importe que `router.js`) — renforce à tort l'impression
   d'« ancien template » chez devs et agents.

Par ailleurs, l'écart au contrat design system a été mesuré :

- Le seed embarqué `frontend/public/design-system/current/` est **identique**
  à `HUBCSS/dist` (v0.3.1) pour les assets runtime (global.css, fonts.css,
  bootstrap-icons, icônes lucide).
- La partie « Hub » du contrat `HUBCSS/docs/HOW2USE.md` (Admin > Design
  System, endpoint `/api/design-system/manifest`, swap runtime) **n'existe
  pas côté Hub** : aucun endpoint, aucune page admin, le nginx de
  distribution HUBCSS (`nginx/design-system.conf`, :8088) n'est référencé
  nulle part. Le vendor manuel est aujourd'hui le **seul** mode réel.

## 2. Décision

**Mode vendor officiel** (choix utilisateur, option KISS) : les assets
runtime HUBCSS sont committés dans chaque app
(`frontend/public/design-system/current/`), embarqués dans l'image nginx au
build, ignorés par le backend. La mise à jour est **manuelle, explicite et
reviewable** (`git diff` avant commit), via un script outillé.

Alternatives écartées (et pourquoi) :

- **Sync runtime Hub** (poll manifest + swap atomique) : le contrat
  documenté dans HOW2USE mais **non implémenté côté Hub** — exigerait de
  construire toute la partie Hub d'abord. YAGNI pour un asset qui change
  rarement. Reste une extension future possible.
- **Chemin `frontend/src/assets/hub-ds/`** : refusé — le chemin
  `public/design-system/current/` est câblé partout (index.html, location
  nginx `no-cache`, sprites référencés par les composants, docs) ; migrer
  ajouterait du churn pour un gain nul.

## 3. Périmètre (5 lots)

### Lot 1 — `scripts/update_design_system.py` (template)

Nouveau script python à la racine du template (copié dans chaque app par le
rsync de `create_app.sh`), dans l'esprit de `sync_socle_version.py` :

- **Source par défaut** : checkout HUBCSS du stack, résolu comme
  `sync_socle_version.py` résout HUBsocle : `APP_DIR.parent.parent / "HUBCSS"`,
  surchargeable par la variable d'environnement `HUBCSS_DIR`.
- **Lecture de `manifest.json`** (racine HUBCSS : version, liste de fichiers,
  sha256). Seuls les **assets runtime** sont copiés (cf. HOW2USE « What An
  App Actually Uses ») : `global.css`, `fonts.css`,
  `bootstrap-icons/bootstrap-icons.css`, `bootstrap-icons/fonts/*`,
  `icons/lucide.svg`. Ni `react/`, ni `python/` (bibliothèque optionnelle,
  hors périmètre).
- **Vérification sha256** de chaque fichier source **avant** toute écriture ;
  mismatch ou manifest absent → message actionnable, exit 1, aucun fichier
  modifié (écriture tout-ou-rien).
- **Destination** : `frontend/public/design-system/current/` (+ copie du
  `manifest.json` dans le dossier → le `git diff` de l'app montre le bump de
  version).
- **Idempotent** : aucune écriture si déjà aligné (message « à jour »).
- **Option `--from <dir>`** : source alternative (répertoire contenant
  `manifest.json` + fichiers, ex. extraction d'un futur `dist.tar.gz` Hub).
- **Cible Makefile** : `make update-ds`.
- Le script sert aussi à rafraîchir le seed du **template lui-même**
  (procédure documentée : `make update-ds` dans le repo template → diff →
  commit).

### Lot 2 — Doc contrat (HUBCSS + README template)

- `HUBCSS/docs/HOW2USE.md` : le **mode vendor devient le mode canonique des
  apps du parc**. Le modèle « Canonical Production Model » (upload Hub,
  manifest, swap runtime) est requalifié en **extension future, non
  implémentée côté Hub à ce jour** (aucun endpoint existant). Le seed du
  template cesse d'être décrit comme simple « fallback ».
- `README.md` du template : section « Mettre à jour le Design System »
  (`make update-ds` → `git diff` → commit ; surcharges uniquement dans
  `app.css`, jamais dans `current/`).

### Lot 3 — Cohérence `INITIALISE --clean` (fix clics)

- `--clean` (défaut) nettoie le démo **des deux côtés** : backend `/api/items`
  (existant) **et** frontend (`ExampleList.jsx` supprimé de l'app scaffoldée
  + imports/références nettoyés via le mécanisme `update_file` sûr de
  INITIALISE — échec explicite si motif absent).
- Nouvelle page d'accueil de l'app scaffoldée : **squelette canonique**
  `PageHeader` + `hub-panel` + `hub-empty-state` (classes HUBCSS), **zéro
  appel API**, structure prête à recevoir la première vraie page.
- `ExampleList.jsx` **reste dans le template** comme référence copiable.
- MSW (`handlers.js`) inchangé : avec l'accueil sans appel API, il ne masque
  plus aucun 404.
- `routes/index.jsx` du template reste l'exemple canonique avec ExampleList ;
  c'est INITIALISE qui le remplace par le squelette lors du scaffold.

### Lot 4 — `sync_socle_version.py` : échec conditionné

- Si la clé `APP_SOCLE_VERSION` est **absente** du `.env` de l'app (cas des
  apps qui n'utilisent pas l'image socle) → **no-op silencieux** (exit 0,
  message info), quelle que soit la présence de l'image locale.
- Si la clé est **présente** (vraie app fine) → comportement actuel conservé
  (alignement + échec actionnable si image absente).

### Lot 5 — Suppression du `App.jsx` mort

- `_clean_app_jsx` ne réécrit plus de `frontend/src/App.jsx`.
- Vérifier que le template lui-même ne shippe pas de `App.jsx` mort non plus
  (si présent et non référencé : suppression).

## 4. Tests et vérification

- **pytest unitaires** (nouveau) :
  - `update_design_system.py` : copie complète + manifest écrit ; sha256
    mismatch → refus total exit 1 ; source absente → message actionnable ;
    `--from` ; idempotence (second run = no-op) ;
  - `sync_socle_version.py` : `.env` sans clé + image absente → exit 0 ;
    `.env` avec clé + image absente → exit 1 (comportement inchangé).
- **Test d'intégration scaffold** : scaffold d'une app de test depuis le
  worktree (répertoire temporaire) → `INITIALISE --clean` → cycle
  `verify-feature` de l'app : boot Docker, logs propres, pytest conteneur,
  UI d'accueil squelette rendue, **zéro 404 réseau**, boutons d'accueil
  fonctionnels. L'app de test est supprimée après vérification (jamais
  committée).
- **Ressortie du template** : `make dev` du template lui-même reste vert
  (accueil démo avec ExampleList fonctionnel).

## 5. Hors périmètre

- Implémentation de la partie Hub de la distribution DS (endpoints manifest,
  admin upload, swap runtime) — extension future.
- Composants React du DS (`dist/react/*`) dans le template — le choix
  CSS-first de la 2.30.0 est maintenu.
- Alignement du checkout `POULIDOR-lab` (submodule template gelé en 2.18.2) —
  tâche distincte, à traiter séparément (`git submodule update --remote` ou
  retrait du checkout).
- Refonte MSW.

## 6. Release

- `HUBapp_TEMPLATE_base` : bump **2.32.0** (minor — feat vendor + fixes) +
  CHANGELOG technique. Merge sérialisé sous lock (étape 4 du skill
  agent-isolation-git), `release-on-main` obligatoire.
- `HUBCSS` : bump **patch** (doc seule) selon les conventions du repo, même
  discipline d'isolation (worktree dédié à l'implémentation).
