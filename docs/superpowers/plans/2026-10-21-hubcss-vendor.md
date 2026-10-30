# Vendor HUBCSS + fixes scaffold — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Officialiser le mode vendor HUBCSS (`make update-ds`, copie vérifiée sha256 depuis le checkout HUBCSS du stack) et corriger les 3 causes racine du scaffold dégradé (page d'accueil cassée par `--clean`, `sync_socle_version` trop strict, `App.jsx` mort).

**Architecture:** Script python stdlib dans `scripts/` copié dans chaque app par le rsync de `create_app.sh` ; source par défaut = checkout `HUBCSS/` du stack (même résolution que `sync_socle_version.py` lit `HUBsocle/`) ; assets runtime committés dans `frontend/public/design-system/current/`. INITIALISE `--clean` écrit une page d'accueil squelette sans appel API. Aucune dépendance réseau.

**Tech Stack:** Python 3 stdlib (argparse, json, hashlib, pathlib, shutil), pytest (backend/tests), Makefile, FastAPI/Docker pour l'intégration.

**Spec:** `docs/superpowers/specs/2026-10-21-hubcss-vendor-design.md` (même dépôt). La spec liste les assets runtime en liste blanche ; ce plan retient la règle par **exclusion** (`react/`, `python/`) — même résultat sur 0.3.1, robuste aux futurs assets. Écart validé en chat.

## Global Constraints

- Assets runtime = tout fichier du `manifest.json` dont le premier segment de chemin n'est **pas** dans `("react", "python")`.
- Source du manifest : `<source>/manifest.json` ; fichiers : `<source>/dist/<chemin-du-manifest>` (layout racine HUBCSS et layout `--from` identiques).
- Écriture **tout-ou-rien** : vérifier tous les sha256 avant de copier le premier fichier. Jamais de suppression de fichiers inconnus dans la destination.
- Script python **stdlib uniquement**, messages français actionnables style `sync_socle_version.py` (emoji + commande à lancer), exit 0/1.
- Chemins : `APP_DIR = Path(__file__).resolve().parents[1]` ; `DEST = APP_DIR/frontend/public/design-system/current` ; `DEFAULT_SOURCE = APP_DIR.parent.parent/HUBCSS`, surcharge env `HUBCSS_DIR`, option `--from <dir>`.
- Aucune version HUBCSS codée en dur (lue du manifest).
- Travail dans le worktree `feat-hubcss-vendor` (existant), discipline git-test-hygiene, commits atomiques par tâche.
- `make update-ds` ne doit jamais toucher le réseau.

## Review Focus

1. **Manifest corrompu ou sha256 faux** → refus total, exit 1, destination intacte. Testé T1 (`test_sync_refuses_on_sha256_mismatch`).
2. **Fichiers inconnus déjà présents dans `current/`** (surcharge locale illégitime) → préservés, jamais écrasés ni supprimés ; la surcharge légitime va dans `app.css` (documenté README, T1).
3. **`.env` sans `APP_SOCLE_VERSION` + image socle absente** (cas général des apps du parc) → `make dev/build/up` passe (exit 0). Testé T2.
4. **Ré-exécution d'INITIALISE sur une app déjà nettoyée** → motifs absents : échec explicite du mécanisme existant, pas de crash silencieux. Vérifié T4 (second run INITIALISE).
5. **Nouvel asset runtime HUBCSS futur** (hors react/python) → copié sans modification du script. Testé T1 (`test_excludes_optional_libraries_only`).

---

### Task 1: `scripts/update_design_system.py` + `make update-ds` + README

**Files:**
- Create: `scripts/update_design_system.py`
- Create: `backend/tests/test_update_design_system.py`
- Modify: `Makefile:20` (`.PHONY`) et nouvelle cible après la ligne 47
- Modify: `README.md` (nouvelle section « Mettre à jour le Design System »)

**Interfaces:**
- Consumes: rien (stdlib).
- Produces (reliés par T4/T5): `main(argv: list[str] | None = None) -> int` ; constantes `APP_DIR`, `DEST_DIR`, `DEFAULT_SOURCE`, `RUNTIME_EXCLUDED = ("react", "python")` ; `load_manifest(source: Path) -> dict` (exit 1 actionnable si absent/invalide) ; `plan_entries(source: Path, manifest: dict) -> list[tuple[str, str]]` (relpath, sha attendu ; filtre exclusion) ; `files_up_to_date(dest: Path, entries) -> bool` ; `sync(source: Path, dest: Path, entries) -> None` (copie `dist/<rel>` → `dest/<rel>` + copie `source/manifest.json` → `dest/manifest.json`).

- [ ] **Step 1: Écrire les tests d'abord** (`backend/tests/test_update_design_system.py`)

En tête : `sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))` puis `import update_design_system as uds`. Fixture `_fake_hubcss(tmp_path)` : écrit `manifest.json` (version `0.3.1-test`, files: global.css, fonts.css, bootstrap-icons/bootstrap-icons.css, icons/lucide.svg + react/Icon.js avec sha valides calculés par le test) et `dist/` avec ces fichiers.

1. `test_sync_copies_runtime_assets_and_manifest` — après `uds.sync(src, dest, entries)` : les 4 assets existent, contenus identiques, `dest/manifest.json` existe, `dest/react` absent.
2. `test_sync_refuses_on_sha256_mismatch` — manifest avec un sha faux → `uds.main` (argv pointant sur cette source) retourne 1 et `dest` reste vide/inchangé.
3. `test_missing_manifest_actionable` — source sans `manifest.json` → exit 1, stderr contient `manifest.json introuvable`.
4. `test_idempotent_no_write` — premier sync, puis mtime_ns des fichiers relevé, second sync → exit 0 et mtimes inchangés.
5. `test_excludes_optional_libraries_only` — `react/Icon.js` listé au manifest mais **absent de dist/** → sync réussit quand même (exit 0).
6. `test_unknown_dest_files_preserved` — `dest/custom.css` préexistant → toujours présent après sync.
7. `test_hubcss_dir_env_override` — `HUBCSS_DIR` pointé sur la fake source → `uds.main([])` utilise cette source (exit 0).

- [ ] **Step 2: Vérifier l'échec** — `cd backend && python -m pytest tests/test_update_design_system.py -v` → FAIL (ModuleNotFoundError: update_design_system).

- [ ] **Step 3: Implémenter `scripts/update_design_system.py`**

Signatures ci-dessus. Corps non déterminé par les tests : la lecture `.env`-free, l'ordre (load → plan → up-to-date? → verify-all-sha256 → copy) et les messages. Style messages : `✅ Design System à jour (0.3.1-test)` / `🔄 Design System 0.3.0 → 0.3.1-test (N fichiers)` / erreurs avec `→` actionnable. `--from DIR` surcharge `DEFAULT_SOURCE`/`HUBCSS_DIR`.

- [ ] **Step 4: Vérifier le passage** — `cd backend && python -m pytest tests/test_update_design_system.py -v` → 7 PASS.

- [ ] **Step 5: Makefile** — ajouter `update-ds` à `.PHONY` (l.20) et la cible (après le bloc `sync-env` l.47) :
```make
update-ds: ## Synchroniser frontend/public/design-system/current depuis HUBCSS du stack
	python3 scripts/update_design_system.py
```

- [ ] **Step 6: README** — section « Mettre à jour le Design System » : `make update-ds` → relire le `git diff` (version visible dans `current/manifest.json`) → commit ; surcharges uniquement dans `frontend/src/app.css`, jamais dans `current/`.

- [ ] **Step 7: Commit** — `git add scripts/update_design_system.py backend/tests/test_update_design_system.py Makefile README.md && git commit -m "feat(ds): update_design_system — vendor HUBCSS vérifié sha256 (make update-ds)"`

### Task 2: `sync_socle_version.py` — échec conditionné à la clé

**Files:**
- Modify: `scripts/sync_socle_version.py` (`main()`, bloc après `if version is None:` vers l.87-96)
- Create: `backend/tests/test_sync_socle_version.py`

**Interfaces:**
- Consumes: module existant (`ENV_PATH`, `ENV_KEY`, `socle_version`, `image_exists`).
- Produces: comportement — clé absente du `.env` → `main() == 0` (message info) **avant** tout appel docker.

- [ ] **Step 1: Tests d'abord** (`backend/tests/test_sync_socle_version.py`) — import scripts via `sys.path` comme T1 ; `monkeypatch` sur `sss.ENV_PATH` (tmp `.env`), `sss.socle_version` → `"2.27.0"`, `sss.image_exists` → `False` :
1. `test_no_env_key_noop_even_if_image_missing` — `.env` sans la clé → `main() == 0`.
2. `test_env_key_present_still_fails` — `.env` avec `APP_SOCLE_VERSION=2.26.0` → `main() == 1`.
3. `test_missing_env_file_noop` — pas de `.env` → `main() == 0`.

- [ ] **Step 2: Vérifier l'échec** — `python -m pytest tests/test_sync_socle_version.py -v` → test 1 et 3 FAIL (exit 1 actuel).

- [ ] **Step 3: Implémenter** — dans `main()`, après le guard `version is None` : lire `ENV_PATH` (absent → 0), si aucune ligne ne commence par `f"{ENV_KEY}="` → print `ℹ️ APP_SOCLE_VERSION absent du .env — app non liée au socle, no-op.` et `return 0`. Le bloc d'échec image-exists reste inchangé ensuite.

- [ ] **Step 4: Vérifier** — les 3 tests PASS + `python -m pytest tests/ -k socle -v` → aucun retour en arrière.

- [ ] **Step 5: Commit** — `git add scripts/sync_socle_version.py backend/tests/test_sync_socle_version.py && git commit -m "fix(socle): sync_socle_version no-op si APP_SOCLE_VERSION absent du .env"`

### Task 3: INITIALISE — accueil squelette + suppression App.jsx mort

**Files:**
- Modify: `ACTIONS/PYTHON/INITIALISE.py` — `_clean_frontend_components` (l.1141 : ajouter `'ExampleList.jsx'` à `demo_components`), `_clean_app_jsx` (l.1157-1215 : remplacer par `_clean_home_page`), appel l.790 (`success &= _clean_home_page(root)`)

**Interfaces:**
- Consumes: `Colors` (INITIALISE), contenu actuel de `frontend/src/routes/index.jsx` (template).
- Produces: en `--clean`, l'app scaffoldée a `routes/index.jsx` = squelette et **plus** de `components/ExampleList.jsx`, **plus** de `App.jsx` écrit.

- [ ] **Step 1: Remplacer `_clean_app_jsx` par `_clean_home_page(root: Path) -> bool`** — écrit en entier `frontend/src/routes/index.jsx` (même mécanisme `write_text`/try-except/print que l'actuel) avec ce contenu exact :

```jsx
import { useAuth } from '../context/AuthContext'
import LoginPrompt from '../components/LoginPrompt'
import PageHeader from '../components/PageHeader'

export default function HomePage() {
  const { isAuthenticated } = useAuth()

  if (!isAuthenticated) {
    return <LoginPrompt />
  }

  return (
    <>
      <PageHeader title="Accueil" meta="structure canonique" />
      <section className="hub-panel">
        <div className="hub-empty-state">
          <div className="hub-empty-state-icon">◆</div>
          <h2 className="hub-empty-state-title">Prêt à démarrer</h2>
          <p className="hub-empty-state-description">
            Créez votre première page dans src/routes/ — référence copiable :
            ExampleList dans le template HUBapp_TEMPLATE_base.
          </p>
        </div>
      </section>
    </>
  )
}
```

Print : `✓ Page d'accueil squelette écrite (sans démo)`.

- [ ] **Step 2: Ajouter `'ExampleList.jsx'`** à `demo_components` dans `_clean_frontend_components`.

- [ ] **Step 3: Vérification syntaxique + cohérence** — `python3 -m py_compile ACTIONS/PYTHON/INITIALISE.py` (OK) ; `grep -n '_clean_app_jsx\|App.jsx' ACTIONS/PYTHON/INITIALISE.py` → aucune occurrence restante ; `grep -n 'ExampleList' ACTIONS/PYTHON/INITIALISE.py` → la ligne `demo_components` uniquement. Le template lui-même reste inchangé (`routes/index.jsx` avec ExampleList conservé).

- [ ] **Step 4: Commit** — `git add ACTIONS/PYTHON/INITIALISE.py && git commit -m "fix(initialise): --clean cohérent — accueil squelette sans API, ExampleList retiré de l'app, App.jsx mort supprimé"`

### Task 4: Rafraîchir le seed du template (dogfooding)

**Files:**
- Modify: `frontend/public/design-system/current/**` (ajout `manifest.json`, fichiers identiques sinon)

- [ ] **Step 1: Exécuter le script dans le template** — `HUBCSS_DIR=/home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBCSS make update-ds` → sortie `🔄 … 0.3.1` (ou `✅ à jour` si manifest déjà présent).
- [ ] **Step 2: Vérifier le diff** — `git status --short frontend/public/design-system/current/` → `manifest.json` ajouté au plus ; `git diff` ne montre **aucune** modif de global.css/fonts/icons (identiques vérifiés au diagnostic).
- [ ] **Step 3: Commit** — `git add frontend/public/design-system/current && git commit -m "chore(ds): seed HUBCSS 0.3.1 tracé (manifest.json embarqué)"`

### Task 5: Test d'intégration scaffold (verify-feature)

**Files:** aucun dans le dépôt (app de test en `/tmp/app-test-vendor`, supprimée en fin de tâche).

- [ ] **Step 1: Scaffold depuis le worktree** — `rsync -a --exclude '.git' --exclude '.worktrees' . /tmp/app-test-vendor/` puis, dans `/tmp/app-test-vendor` : `python3 INITIALISE.py --slug app-test-vendor --clean` (relire les options réelles du wrapper `INITIALISE.sh`/options dict l.283 si les noms diffèrent ; mode clean = défaut).
- [ ] **Step 2: Vérifier le scaffold** — `/tmp/app-test-vendor/frontend/src` : pas de `App.jsx`, pas de `components/ExampleList.jsx`, `routes/index.jsx` = squelette ; `scripts/update_design_system.py` présent ; `scripts/sync_socle_version.py` no-op validé en conditions réelles (HUBsocle absent d'un stack /tmp → `make sync-env` exit 0).
- [ ] **Step 2b: Ré-exécution INITIALISE** — relancer `python3 INITIALISE.py --slug app-test-vendor --clean` sur l'app déjà nettoyée → échecs **explicites** éventuels (mécanisme `update_file`) acceptés, mais `routes/index.jsx` reste le squelette, aucun `ExampleList.jsx`/`App.jsx` réapparu, aucun crash Python.
- [ ] **Step 3: Cycle verify-feature de l'app de test** — `make build && make up` (depuis `/tmp/app-test-vendor`), logs de boot propres, `docker compose exec api python -m pytest` vert, `curl` sur `/` et `/api/health` ; UI : ouvrir l'app dans le navigateur (port du `.env`) → accueil squelette rendu (PageHeader + empty-state HUBCSS), **zéro 404 réseau**, zéro erreur console. Si INITIALISE exige des interactions Hub indisponibles hors stack : noter l'écart, compléter le `.env` à la main (ports/version), et le mentionner dans le compte-rendu de la tâche.
- [ ] **Step 4: Nettoyage** — `docker compose down -v --rmi local` puis `rm -rf /tmp/app-test-vendor`. Rien de committé dans cette tâche.

### Task 6: Doc contrat HUBCSS (repo séparé, worktree séparé)

**Files:**
- Modify: `HUBCSS/docs/HOW2USE.md` (sections « Canonical Production Model » et « Runtime Asset Requirement »)

- [ ] **Step 1: Isoler HUBCSS** — `bash /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/scripts/parc-isolate docs/vendor-mode "HOW2USE : mode vendor canonique (parc)"` depuis `HUBCSS/`.
- [ ] **Step 2: Éditer HOW2USE.md** — « Canonical Production Model » requalifié : intro indiquant que **le mode vendor est le mode canonique des apps du parc aujourd'hui** ; le modèle Hub (upload, manifest, swap runtime) marqué **extension future non implémentée** (aucun endpoint Hub existant) ; « Runtime Asset Requirement » : le template vendore `current/` (committé) mis à jour via `make update-ds`, le seed n'est plus un « fallback » mais l'asset réel.
- [ ] **Step 3: Commit** (sur la branche HUBCSS) — `git add docs/HOW2USE.md && git commit -m "docs: mode vendor = contrat canonique des apps du parc ; sync Hub = extension future"`. Merge + release patch HUBCSS : phase finalisation (étape 4, lock + release-on-main), pas dans ce plan.

### Task 7: Vérification globale + préparation release

- [ ] **Step 1: Suite complète** — `cd backend && python -m pytest tests/ -v` → tout vert ; `git status` propre.
- [ ] **Step 2: Template fait vivant** — `make dev` du worktree template → accueil démo (ExampleList) fonctionnel, `make update-ds` → `✅ à jour`. Couper ensuite.
- [ ] **Step 3: Release-on-main (préparation sur la branche)** — invoquer le skill `release-on-main` : bump **2.32.0** (`VERSION`), entrée CHANGELOG technique (vendor DS, fix accueil --clean, fix socle no-op, suppression App.jsx mort), puis STOP — merge finalisé sous lock (étape 4 agent-isolation-git) après validation humaine.
- [ ] **Step 4: Commit release** — `git add VERSION CHANGELOG.md && git commit -m "chore(release): bump 2.32.0 + changelog — vendor HUBCSS + fixes scaffold"` et `git push`.
