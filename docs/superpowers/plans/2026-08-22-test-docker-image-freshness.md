# Garde de fraîcheur d'image pour `make test-docker` — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Empêcher `make test-docker` / `make test-docker-cov` de tester une image Docker api périmée : auto-rebuild transparent si les sources sont plus récentes que l'image.

**Architecture:** Un script stdlib `ACTIONS/PYTHON/check_image_freshness.py` compare le mtime le plus récent des sources surveillées (`backend/**` caches exclus, `Dockerfile.backend`, `VERSION`) à la date de création de l'image (`docker image inspect .Created`). Une cible Makefile interne `ensure-api-fresh` lance le script et, sur « périmé » (exit 1), enchaîne `sync-env` → `build api` → `up -d api` avant pytest. En mode dev (backend monté dans `/app`), le script sort 0 sans rien toucher.

**Tech Stack:** Python 3.11 stdlib uniquement (pathlib, subprocess, datetime, json, unittest.mock), GNU Make, Docker Compose v2, pytest pour les tests unitaires.

**Spec :** `docs/superpowers/specs/2026-08-22-test-docker-image-freshness-design.md`

## Global Constraints

- Stdlib uniquement — aucune nouvelle dépendance Python (convention `ACTIONS/PYTHON/`).
- Codes de sortie du script (contrat consommé par le Makefile) : `0` = frais ou mode dev · `1` = périmé/absent → rebuild · `2` = erreur bloquante.
- Sources surveillées : `backend/**` + `Dockerfile.backend` + `VERSION`.
- Exclusions obligatoires : `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `htmlcov/`, `.venv/`, `venv/`, `node_modules/`, `*.pyc`, `*.pyo`, `.coverage*`.
- Le script ne doit **jamais** recréer le conteneur quand le mode dev est détecté (mount `backend` → `/app`).
- Commandes docker avec `-f docker-compose.yml` (base uniquement), lancées depuis la racine de l'app (cwd de make).
- Messages en français, style des scripts existants (emojis d'action ✅ 🔨 ♻️ 🧪 ❌ ⚠️ 📦).
- Tout `git push`/merge vers `main` exige le skill `release-on-main` (bump VERSION + CHANGELOG) — hors périmètre de ce plan, à appliquer au moment du push.

## File Structure

- Create: `ACTIONS/PYTHON/check_image_freshness.py` — le garde entier (logique pure + couche docker + main). Un seul fichier, responsabilité unique, comme `sync_hub_host.py`.
- Create: `ACTIONS/PYTHON/test_check_image_freshness.py` — tests unitaires docker mocké, convention de `test_sync_hub_host.py` (pytest + unittest.mock, import direct du module).
- Modify: `Makefile` — cible `ensure-api-fresh` + branchement `test-docker` / `test-docker-cov`.
- Sandbox (copies temporaires de validation, pas commitées ici) : `../APPS/test-template/ACTIONS/PYTHON/check_image_freshness.py` et `../APPS/test-template/Makefile`.

---

### Task 1: Branche + script — logique pure (mtime source, exclusions, parsing RFC3339)

**Files:**
- Create: `ACTIONS/PYTHON/test_check_image_freshness.py`
- Create: `ACTIONS/PYTHON/check_image_freshness.py`

**Interfaces:**
- Consumes: rien (première tâche).
- Produces (utilisées par Task 2) :
  - `find_newest_source(root: Path) -> tuple[Path, float] | None`
  - `parse_rfc3339(value: str) -> datetime` (tz-aware)
  - constantes `ROOT: Path`, `COMPOSE_BASE: list[str]`

- [ ] **Step 1: Créer la branche de travail**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base
git checkout -b feat/test-docker-image-freshness
```

Expected: `Switched to a new branch 'feat/test-docker-image-freshness'` (le commit du spec `da1c33c` est emporté).

- [ ] **Step 2: Écrire les tests échouants (logique pure)**

Créer `ACTIONS/PYTHON/test_check_image_freshness.py` :

```python
#!/usr/bin/env python3
"""Tests unitaires de check_image_freshness.py — stdlib + pytest, docker mocké."""
import os
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

import check_image_freshness as cif


def _set_mtime(path, ts):
    """Fixe atime/mtime explicites (tests déterministes)."""
    os.utime(path, (ts, ts))


# --- find_newest_source ---

def test_find_newest_backend_file(tmp_path):
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    main = backend / "main.py"
    main.touch()
    test_x = backend / "tests" / "test_x.py"
    test_x.touch()
    _set_mtime(main, 1000)
    _set_mtime(test_x, 2000)
    newest, ts = cif.find_newest_source(tmp_path)
    assert newest == test_x
    assert ts == 2000


def test_find_newest_excludes_artifacts(tmp_path):
    backend = tmp_path / "backend"
    main = backend / "main.py"
    main.touch()
    _set_mtime(main, 100)
    for rel in [
        "__pycache__/x.pyc",
        ".pytest_cache/CACHEDIR.TAG",
        "htmlcov/index.html",
        ".venv/lib.py",
        "venv/lib.py",
        ".coverage",
        ".coverage.123",
    ]:
        p = backend / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()
        _set_mtime(p, 99999)
    newest, ts = cif.find_newest_source(tmp_path)
    assert newest == main
    assert ts == 100


def test_find_newest_version_wins(tmp_path):
    backend = tmp_path / "backend"
    backend.mkdir()
    main = backend / "main.py"
    main.touch()
    version = tmp_path / "VERSION"
    version.write_text("1.2.3\n")
    _set_mtime(main, 1000)
    _set_mtime(version, 3000)
    newest, ts = cif.find_newest_source(tmp_path)
    assert newest == version
    assert ts == 3000


def test_find_newest_dockerfile_wins(tmp_path):
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "main.py").touch()
    _set_mtime(backend / "main.py", 1000)
    dockerfile = tmp_path / "Dockerfile.backend"
    dockerfile.write_text("FROM python:3.11-slim\n")
    _set_mtime(dockerfile, 4000)
    newest, ts = cif.find_newest_source(tmp_path)
    assert newest == dockerfile
    assert ts == 4000


def test_find_newest_empty_root_returns_none(tmp_path):
    assert cif.find_newest_source(tmp_path) is None


# --- parse_rfc3339 ---

def test_parse_rfc3339_plain_utc():
    dt = cif.parse_rfc3339("2026-08-22T14:35:02Z")
    assert dt == datetime(2026, 8, 22, 14, 35, 2, tzinfo=timezone.utc)


def test_parse_rfc3339_nanoseconds_truncated():
    dt = cif.parse_rfc3339("2026-08-22T14:35:02.123456789Z")
    assert dt.microsecond == 123456
    assert dt.tzinfo is not None
```

- [ ] **Step 3: Vérifier que les tests échouent**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base/ACTIONS/PYTHON
python3 -m pytest test_check_image_freshness.py -v
```

Expected: collection ERROR — `ModuleNotFoundError: No module named 'check_image_freshness'`.

- [ ] **Step 4: Implémentation minimale (partie logique pure)**

Créer `ACTIONS/PYTHON/check_image_freshness.py` :

```python
#!/usr/bin/env python3
"""Garde de fraîcheur de l'image Docker api pour `make test-docker`.

Appelé par la cible Makefile `ensure-api-fresh` (avant test-docker /
test-docker-cov). Compare le mtime le plus récent des sources surveillées
(backend/**, Dockerfile.backend, VERSION — caches exclus) avec la date de
création de l'image Docker du service api.

En mode dev (backend monté dans /app via docker-compose.dev.yml), la garde
est ignorée : les tests exécutent la source montée, fraîche par construction.

Codes de sortie :
  0 — image à jour, ou mode dev détecté
  1 — image périmée ou absente → rebuild nécessaire
  2 — erreur bloquante (docker injoignable, réponse inattendue...)
"""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_BASE = ["docker", "compose", "-f", "docker-compose.yml"]

# Artefacts exclus du calcul de fraîcheur (sinon faux positifs permanents)
EXCLUDED_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "htmlcov",
    ".venv",
    "venv",
    "node_modules",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
EXCLUDED_NAME_PREFIXES = (".coverage",)

# Sources hors backend/ qui influencent l'image api
EXTRA_WATCHED = ("Dockerfile.backend", "VERSION")


def is_excluded(path: Path) -> bool:
    """True si le chemin est un artefact/cache à ignorer."""
    if path.suffix in EXCLUDED_SUFFIXES:
        return True
    if path.name.startswith(EXCLUDED_NAME_PREFIXES):
        return True
    return any(part in EXCLUDED_DIRS for part in path.parts)


def find_newest_source(root: Path) -> tuple[Path, float] | None:
    """Source la plus récente parmi backend/** (exclusions appliquées),
    Dockerfile.backend et VERSION. Retourne (chemin, mtime) ou None."""
    candidates: list[Path] = []
    backend = root / "backend"
    if backend.is_dir():
        candidates.extend(
            p for p in backend.rglob("*") if p.is_file() and not is_excluded(p)
        )
    for name in EXTRA_WATCHED:
        p = root / name
        if p.is_file():
            candidates.append(p)
    if not candidates:
        return None
    newest = max(candidates, key=lambda p: p.stat().st_mtime)
    return newest, newest.stat().st_mtime


def parse_rfc3339(value: str) -> datetime:
    """Parse une date docker (.Created, RFC3339 avec nanosecondes possibles).

    fromisoformat (3.11) refuse plus de 6 chiffres fractionnaires → on tronque.
    """
    if "." in value:
        head, _, tail = value.partition(".")
        digits = tail[: len(tail) - len(tail.lstrip("0123456789"))]
        tz_suffix = tail[len(digits):]
        value = f"{head}.{digits[:6]}{tz_suffix}"
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
```

- [ ] **Step 5: Vérifier que les tests passent**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base/ACTIONS/PYTHON
python3 -m pytest test_check_image_freshness.py -v
```

Expected: `7 passed`.

- [ ] **Step 6: Commit**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base
git add ACTIONS/PYTHON/check_image_freshness.py ACTIONS/PYTHON/test_check_image_freshness.py
git commit -m "feat(freshness): calcul du mtime source (backend + Dockerfile.backend + VERSION)"
```

---

### Task 2: Script — couche docker (mode dev, fraîcheur image, main + codes de sortie)

**Files:**
- Modify: `ACTIONS/PYTHON/test_check_image_freshness.py` (ajout des tests docker)
- Modify: `ACTIONS/PYTHON/check_image_freshness.py` (ajout couche docker)

**Interfaces:**
- Consumes (Task 1): `find_newest_source`, `parse_rfc3339`, `ROOT`, `COMPOSE_BASE`.
- Produces :
  - `run(cmd: list[str]) -> str` — stdout stripé ; lève `RuntimeError` si retour non nul
  - `container_is_dev(root: Path, container_id: str) -> bool`
  - `image_created_ts(image_id: str) -> float` (timestamp Unix)
  - `main() -> int` — contrat `0`/`1`/`2` consommé par le Makefile (Task 3)

- [ ] **Step 1: Écrire les tests échouants (couche docker, tout mocké)**

Ajouter à la fin de `ACTIONS/PYTHON/test_check_image_freshness.py` :

```python
# --- couche docker (mockée) ---

def _make_fake_run(script):
    """Fabrique un fake de cif.run piloté par un dictionnaire {fragment: sortie}."""
    def fake_run(cmd):
        for fragment, out in script.items():
            if fragment in cmd:
                if isinstance(out, Exception):
                    raise out
                return out
        raise AssertionError(f"commande inattendue: {cmd}")
    return fake_run


def test_run_raises_on_nonzero():
    fake = type("R", (), {"returncode": 1, "stdout": "", "stderr": "boom"})()
    with patch.object(cif, "subprocess") as mock_sp:
        mock_sp.run.return_value = fake
        with pytest.raises(RuntimeError, match="boom"):
            cif.run(["docker", "ps"])


def test_main_fresh_returns_0(tmp_path, capsys):
    src = tmp_path / "backend" / "main.py"
    fake = _make_fake_run({
        "ps": "",
        "images": "sha256:abc",
        "image": "2026-08-22T14:35:02.123456789Z",
    })
    with patch.object(cif, "ROOT", tmp_path), \
         patch.object(cif, "find_newest_source", return_value=(src, 100.0)), \
         patch.object(cif, "run", side_effect=fake):
        assert cif.main() == 0
    assert "à jour" in capsys.readouterr().out


def test_main_stale_returns_1(tmp_path, capsys):
    src = tmp_path / "backend" / "main.py"
    fake = _make_fake_run({
        "ps": "",
        "images": "sha256:abc",
        "image": "1970-01-01T00:00:01Z",
    })
    with patch.object(cif, "ROOT", tmp_path), \
         patch.object(cif, "find_newest_source", return_value=(src, 100.0)), \
         patch.object(cif, "run", side_effect=fake):
        assert cif.main() == 1
    assert "périmée" in capsys.readouterr().out


def test_main_image_missing_returns_1(tmp_path, capsys):
    src = tmp_path / "backend" / "main.py"
    fake = _make_fake_run({"ps": "", "images": ""})
    with patch.object(cif, "ROOT", tmp_path), \
         patch.object(cif, "find_newest_source", return_value=(src, 100.0)), \
         patch.object(cif, "run", side_effect=fake):
        assert cif.main() == 1
    assert "absente" in capsys.readouterr().out


def test_main_dev_mode_returns_0(tmp_path, capsys):
    src = tmp_path / "backend" / "main.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.touch()
    _set_mtime(src, 9999999999)  # périmé si la garde s'appliquait
    import json
    mounts = json.dumps([
        {"Type": "bind", "Source": str(tmp_path / "backend"), "Destination": "/app"}
    ])
    fake = _make_fake_run({"ps": "abc123", "inspect": mounts})
    with patch.object(cif, "ROOT", tmp_path), \
         patch.object(cif, "run", side_effect=fake):
        assert cif.main() == 0
    assert "Mode dev" in capsys.readouterr().out


def test_main_docker_error_returns_2(tmp_path, capsys):
    src = tmp_path / "backend" / "main.py"
    fake = _make_fake_run({"ps": RuntimeError("docker: Cannot connect to the daemon")})
    with patch.object(cif, "ROOT", tmp_path), \
         patch.object(cif, "find_newest_source", return_value=(src, 100.0)), \
         patch.object(cif, "run", side_effect=fake):
        assert cif.main() == 2
    captured = capsys.readouterr()
    assert "erreur" in (captured.out + captured.err).lower()
```

- [ ] **Step 2: Vérifier que les nouveaux tests échouent**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base/ACTIONS/PYTHON
python3 -m pytest test_check_image_freshness.py -v
```

Expected: les 7 tests initiaux PASS ; les 6 nouveaux FAIL (`AttributeError: module 'check_image_freshness' has no attribute 'run'` / `main`).

- [ ] **Step 3: Implémenter la couche docker**

Ajouter à la fin de `ACTIONS/PYTHON/check_image_freshness.py` (et ajouter `import json` en tête des imports) :

```python
def run(cmd: list[str]) -> str:
    """Exécute une commande, retourne stdout stripé. RuntimeError si échec."""
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"échec : {' '.join(cmd)}\n{proc.stderr.strip()}")
    return proc.stdout.strip()


def container_is_dev(root: Path, container_id: str) -> bool:
    """True si le conteneur api monte ./backend vers /app (overlay dev)."""
    mounts_json = run(["docker", "inspect", "--format", "{{json .Mounts}}", container_id])
    for mount in json.loads(mounts_json or "[]"):
        if mount.get("Destination") == "/app":
            try:
                if Path(mount.get("Source", "")).resolve() == (root / "backend").resolve():
                    return True
            except OSError:
                continue
    return False


def image_created_ts(image_id: str) -> float:
    """Timestamp Unix de création de l'image (docker image inspect .Created)."""
    created = run(["docker", "image", "inspect", "--format", "{{.Created}}", image_id])
    return parse_rfc3339(created).timestamp()


def main() -> int:
    newest = find_newest_source(ROOT)
    if newest is None:
        print("⚠️  Aucune source surveillée (backend/ absent ?) — garde ignorée.")
        return 0

    try:
        # Conteneur api existant (running ou arrêté) ? → détection mode dev
        container_id = run([*COMPOSE_BASE, "ps", "-aq", "api"])
        if container_id and container_is_dev(ROOT, container_id):
            print("🧪 Mode dev détecté (backend monté dans /app) — garde ignorée.")
            return 0

        image_id = run([*COMPOSE_BASE, "images", "-q", "api"])
        if not image_id:
            print("📦 Image api absente — rebuild requis.")
            return 1
        image_ts = image_created_ts(image_id)
    except (RuntimeError, ValueError) as exc:
        print(f"❌ Erreur docker : {exc}", file=sys.stderr)
        return 2

    src_path, src_ts = newest
    if src_ts > image_ts:
        src_dt = datetime.fromtimestamp(src_ts, tz=timezone.utc)
        img_dt = datetime.fromtimestamp(image_ts, tz=timezone.utc)
        print(f"🔨 Image api périmée — source plus récente : {src_path.relative_to(ROOT)}")
        print(f"   Source : {src_dt.isoformat(timespec='seconds')}")
        print(f"   Image  : {img_dt.isoformat(timespec='seconds')}")
        print("♻️  Rebuild automatique avant les tests…")
        return 1

    img_dt = datetime.fromtimestamp(image_ts, tz=timezone.utc)
    print(f"✅ Image api à jour (build {img_dt.isoformat(timespec='seconds')}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Vérifier que tous les tests passent**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base/ACTIONS/PYTHON
python3 -m pytest test_check_image_freshness.py -v
```

Expected: `13 passed`.

- [ ] **Step 5: Contrôle anti-régression des scripts voisins**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base/ACTIONS/PYTHON
python3 -m pytest test_sync_hub_host.py -v
```

Expected: tous PASS (aucune modification de `sync_hub_host.py`, contrôle de sanité).

- [ ] **Step 6: Commit**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base
git add ACTIONS/PYTHON/check_image_freshness.py ACTIONS/PYTHON/test_check_image_freshness.py
git commit -m "feat(freshness): couche docker — mode dev, fraîcheur image, codes de sortie 0/1/2"
```

---

### Task 3: Makefile — cible `ensure-api-fresh` + branchement des cibles test

**Files:**
- Modify: `Makefile` (bloc `.PHONY` lignes 20-24 + section `# === TESTS ===` lignes 130-142)

**Interfaces:**
- Consumes: le contrat d'exit codes du script (`0`/`1`/`2`, Task 2).
- Produces: cible `ensure-api-fresh`, prérequis de `test-docker` et `test-docker-cov`.

Pas de test unitaire possible (Makefile) — la validation est le Task 4 (scénarios end-to-end) + `make help` ici.

- [ ] **Step 1: Ajouter `ensure-api-fresh` au `.PHONY`**

Dans `Makefile`, remplacer :

```make
.PHONY: help sync-env sync-hub-host ssl dev up-dev build up down down-dev \
        restart restart-api restart-frontend logs logs-api logs-db \
        test test-cov test-docker test-docker-cov health health-detailed version \
        db-shell clean clean-all init ai-index bump-patch bump-minor bump-major \
        refresh-design-seed sync-hub-tooling sync-hub-tooling-check
```

par :

```make
.PHONY: help sync-env sync-hub-host ssl dev up-dev build up down down-dev \
        restart restart-api restart-frontend logs logs-api logs-db \
        ensure-api-fresh test test-cov test-docker test-docker-cov \
        health health-detailed version \
        db-shell clean clean-all init ai-index bump-patch bump-minor bump-major \
        refresh-design-seed sync-hub-tooling sync-hub-tooling-check
```

- [ ] **Step 2: Insérer la cible et brancher les deux cibles test**

Dans `Makefile`, remplacer :

```make
test-docker: ## Lancer pytest dans le conteneur api (env Docker, image runtime)
	$(COMPOSE) exec api python -m pytest -v

test-docker-cov: ## Pytest + couverture dans le conteneur api
	$(COMPOSE) exec api python -m pytest --cov=. --cov-report=term-missing -v
```

par :

```make
ensure-api-fresh: ## (interne) Rebuilder l'image api si les sources sont plus récentes
	@python3 ACTIONS/PYTHON/check_image_freshness.py; rc=$$?; \
	if [ $$rc -eq 1 ]; then \
		$(MAKE) sync-env && $(COMPOSE) build api && $(COMPOSE) up -d api; \
	elif [ $$rc -ne 0 ]; then exit $$rc; fi

test-docker: ensure-api-fresh ## Lancer pytest dans le conteneur api (env Docker, image runtime)
	$(COMPOSE) exec api python -m pytest -v

test-docker-cov: ensure-api-fresh ## Pytest + couverture dans le conteneur api
	$(COMPOSE) exec api python -m pytest --cov=. --cov-report=term-missing -v
```

Notes pour l'implémenteur : `sync-env` n'est appelé que dans la branche rebuild (rafraîchit `APP_VERSION` = build arg du compose si `VERSION` a changé). `up -d api` démarre postgres via `depends_on` ; le frontend n'est jamais touché.

- [ ] **Step 3: Vérifier la syntaxe et l'aide**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base
make -n test-docker && make help | grep -E "test-docker|ensure"
```

Expected: le dry-run affiche la recette de `ensure-api-fresh` puis `docker compose -f docker-compose.yml exec api python -m pytest -v` ; `make help` liste `ensure-api-fresh`, `test-docker`, `test-docker-cov`.

- [ ] **Step 4: Commit**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/HUBapp_TEMPLATE_base
git add Makefile
git commit -m "feat(make): ensure-api-fresh — auto-rebuild de l'image api avant test-docker/cov"
```

---

### Task 4: Validation end-to-end dans l'app sandbox `APPS/test-template`

**Files:**
- Create (copie sandbox, non commitée) : `../APPS/test-template/ACTIONS/PYTHON/check_image_freshness.py`
- Modify (copie sandbox, non commitée) : `../APPS/test-template/Makefile`

**Interfaces:**
- Consumes: tout ce qui précède (script + Makefile).
- Produces: preuve que les 4 scénarios du spec passent. **Aucun commit.**

- [ ] **Step 1: Déployer les fichiers dans la sandbox**

D'abord vérifier la divergence AVANT d'écraser : si le Makefile de test-template diverge du template (autre que nos 2 éditions du Task 3), appliquer les éditions à la main au lieu de copier, et le signaler dans le rapport.

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR
diff HUBapp_TEMPLATE_base/Makefile APPS/test-template/Makefile || true
cp HUBapp_TEMPLATE_base/ACTIONS/PYTHON/check_image_freshness.py APPS/test-template/ACTIONS/PYTHON/
cp HUBapp_TEMPLATE_base/Makefile APPS/test-template/Makefile
```

- [ ] **Step 2: Scénario « image fraîche » — aucun rebuild**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/APPS/test-template
make up
make test-docker
```

Expected: `✅ Image api à jour (build …)` puis la suite pytest s'exécute et passe. Aucun log de build Docker.

- [ ] **Step 3: Scénario « image périmée » — auto-rebuild**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/APPS/test-template
touch backend/main.py
make test-docker
```

Expected: `🔨 Image api périmée — source plus récente : backend/main.py` + `♻️ Rebuild automatique…`, puis build de l'image, `up -d api`, puis pytest PASS. Relancer `make test-docker` immédiatement → `✅ Image api à jour` (pas de double rebuild).

- [ ] **Step 4: Scénario « mode dev » — garde ignorée, conteneur dev intact**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/APPS/test-template
make down
make up-dev
sleep 10 && make logs-api 2>&1 | tail -5   # attendre "Application startup complete" puis Ctrl+C
make test-docker
docker inspect $(docker compose -f docker-compose.yml -f docker-compose.dev.yml ps -q api) \
  --format '{{json .Mounts}}' | grep -o '"Destination":"/app"'
```

Expected: `🧪 Mode dev détecté (backend monté dans /app) — garde ignorée.` puis pytest PASS ; le mount `backend → /app` est toujours présent (le conteneur n'a pas été recréé en mode prod).

- [ ] **Step 5: Scénario « test-docker-cov » — même garde**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/APPS/test-template
touch backend/main.py
make test-docker-cov
```

Expected: garde déclenchée (`🔨 … périmée`), rebuild, pytest+couverture PASS.

- [ ] **Step 6: Nettoyage sandbox**

```bash
cd /home/kkleskk/MyCOMPANY/HUB_stack/POULIDOR/APPS/test-template
make down-dev
```

Expected: services dev arrêtés. Les fichiers copiés restent dans la sandbox (app de test — c'est son rôle).

- [ ] **Step 7: Bilan de vérification (verification-before-completion)**

Repasser les points suivants AVANT de déclarer le travail terminé — chaque affirmation doit être appuyée par une sortie de commande observée :

1. `python3 -m pytest test_check_image_freshness.py -v` (ACTIONS/PYTHON du template) → 13 passed.
2. Les 4 scénarios sandbox ont produit les messages attendus (✅ / 🔨+♻️ / 🧪 / garde sur cov).
3. `make -n test-docker` dans le template montre bien la recette enchaînée.
4. `git status` propre sur `HUBapp_TEMPLATE_base` (tout commité sur `feat/test-docker-image-freshness`).

Rappel : tout push/merge vers `main` (template ou méta-repo) exige d'abord le skill `release-on-main` (bump VERSION + CHANGELOG technique du template). Le merge final de `feat/test-docker-image-freshness` vers `main` suit la procédure `agent-isolation-git`/`release-on-main` du parc — hors de ce plan.
