# Découverte/synchronisation auto de l'IP du Hub via sync-env — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permettre à `make sync-env` de découvrir et mettre à jour automatiquement `HUB_HOST` quand le serveur change d'IP, via une cible dédiée `make sync-hub-host` pour le changement guidé.

**Architecture:** Un nouveau script Python `ACTIONS/PYTHON/sync_hub_host.py` interroge `GET /api/config/hub-host` du Hub via une liste ordonnée de candidats (`HUB_HOST` courant, `localhost`, `127.0.0.1`, IP locale, `host.docker.internal`). `sync-env` l'appelle en mode `--quiet` (silencieux, non-bloquant) en première étape ; la cible `sync-hub-host` l'appelle en mode interactif (prompt de secours) ou avec un override `HUB_HOST=x.x.x.x`.

**Tech Stack:** Python 3 stdlib (`argparse`, `json`, `socket`, `urllib.request`, `pathlib`), pytest, Make, bash.

## Global Constraints

- **Python stdlib uniquement** pour `sync_hub_host.py` — aucune dépendance externe (le script doit tourner dans l'environnement minimal du `make` pré-vol, comme `allocate_ports.py`).
- **Pas de modification** de `backend/`, `frontend/`, `nginx*.conf`, `docker-compose*.yml`, `ACTIONS/PYTHON/allocate_ports.py` (hors-scope validé).
- **Pas de push vers `main`** sans la release gate `release-on-main` (bump `VERSION` `2.10.0 → 2.11.0` + entrée `CHANGELOG.md`).
- Endpoint consommé : `GET /api/config/hub-host` — **confirmé public** (aucun décorateur d'auth côté `HUB_base/hub/app/main.py` L.725). Pas de token requis.
- Timeout par candidat : **1.5 s**. On n'écrit `HUB_HOST` que si l'IP découverte **diffère** de la valeur courante.
- Convention : un script Python par concern dans `ACTIONS/PYTHON/` (pattern existant). On duplique le pattern `read_env`/`set_env_var` de `allocate_ports.py` (pas de factorisation inter-scripts, pour éviter le couplage).

## File Structure

| Fichier | Responsabilité | Action |
|---|---|---|
| `ACTIONS/PYTHON/sync_hub_host.py` | Découverte IP du Hub + CLI (`--quiet`, `--hub-host`) | Créer |
| `ACTIONS/PYTHON/test_sync_hub_host.py` | Tests unitaires du script (mock `urllib`/`socket`) | Créer |
| `Makefile` | Cible `sync-hub-host`, intégration dans `sync-env`, `.PHONY` complet | Modifier |
| `.env.example` | Commentaire sous `HUB_HOST` | Modifier |
| `README.md` | Section « Changement d'IP du serveur » | Modifier |
| `CHANGELOG.md` | Entrée `## [2.11.0]` | Modifier |
| `VERSION` | `2.10.0` → `2.11.0` | Modifier |

---

## Task 0: Isolation git

Le template `HUBapp_TEMPLATE_base` est un sous-module git sur `main`. Avant toute modification de code, on crée une branche de feature pour ne pas polluer `main`, et on y committe le spec déjà écrit.

**Files:**
- Néant (configuration git uniquement)

- [ ] **Step 1: Créer la branche de feature dans le template**

```bash
cd HUBapp_TEMPLATE_base
git checkout -b feat/sync-env-hub-host
```

Expected: `Switched to a new branch 'feat/sync-env-hub-host'`

- [ ] **Step 2: Committer le spec de design sur la branche**

```bash
cd HUBapp_TEMPLATE_base
git add docs/superpowers/specs/2026-08-12-sync-env-hub-host-discovery-design.md docs/superpowers/plans/2026-08-12-sync-env-hub-host-discovery.md
git commit -m "docs: spec + plan — découverte auto IP du Hub via sync-env"
```

Expected: commit créé avec les deux fichiers spec/plan.

---

## Task 1: Helpers du script (`read_env`, `set_env_var`, `get_local_ip`)

**Files:**
- Create: `ACTIONS/PYTHON/sync_hub_host.py`
- Test: `ACTIONS/PYTHON/test_sync_hub_host.py`

**Interfaces:**
- Produces:
  - `read_env(path: Path) -> dict`
  - `set_env_var(path: Path, key: str, value: str) -> bool` (True si valeur changée)
  - `get_local_ip() -> str | None` (IP locale, exclut `172.x` Docker)

- [ ] **Step 1: Créer le squelette du script + le fichier de test**

Créer `ACTIONS/PYTHON/sync_hub_host.py` :

```python
#!/usr/bin/env python3
"""Découverte et synchronisation de l'IP du Hub.

Appelé par `make sync-env` (mode --quiet, silencieux/non-bloquant) et par
`make sync-hub-host` (mode interactif, avec prompt de secours, ou --hub-host X
pour forcer). Interroge GET /api/config/hub-host du Hub.
"""
from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
```

Créer `ACTIONS/PYTHON/test_sync_hub_host.py` :

```python
#!/usr/bin/env python3
"""Tests unitaires de sync_hub_host.py — stdlib uniquement (pas de dépendance pytest externe)."""
import json
from unittest.mock import MagicMock

import sync_hub_host


# --- read_env ---

def test_read_env_parses_pairs(tmp_path):
    env = tmp_path / ".env"
    env.write_text("HUB_HOST=1.2.3.4\nHUB_API_PORT=8000\n")
    result = sync_hub_host.read_env(env)
    assert result == {"HUB_HOST": "1.2.3.4", "HUB_API_PORT": "8000"}


def test_read_env_ignores_comments_and_blank(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# un commentaire\n\nHUB_HOST=1.2.3.4\n  \n")
    result = sync_hub_host.read_env(env)
    assert result == {"HUB_HOST": "1.2.3.4"}


def test_read_env_missing_file_returns_empty(tmp_path):
    result = sync_hub_host.read_env(tmp_path / "absent.env")
    assert result == {}


# --- set_env_var ---

def test_set_env_var_updates_existing_returns_true(tmp_path):
    env = tmp_path / ".env"
    env.write_text("HUB_HOST=old\n")
    changed = sync_hub_host.set_env_var(env, "HUB_HOST", "new")
    assert changed is True
    assert env.read_text() == "HUB_HOST=new\n"


def test_set_env_var_no_change_returns_false(tmp_path):
    env = tmp_path / ".env"
    env.write_text("HUB_HOST=same\n")
    changed = sync_hub_host.set_env_var(env, "HUB_HOST", "same")
    assert changed is False
    assert env.read_text() == "HUB_HOST=same\n"


def test_set_env_var_appends_missing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("API_PORT=8000\n")
    changed = sync_hub_host.set_env_var(env, "HUB_HOST", "1.2.3.4")
    assert changed is True
    content = env.read_text()
    assert "API_PORT=8000" in content
    assert "HUB_HOST=1.2.3.4" in content


# --- get_local_ip ---

def test_get_local_ip_returns_ip(monkeypatch):
    fake_sock = MagicMock()
    fake_sock.getsockname.return_value = ("192.168.1.50", 12345)
    monkeypatch.setattr(socket, "socket", lambda *a, **k: fake_sock)
    assert sync_hub_host.get_local_ip() == "192.168.1.50"


def test_get_local_ip_excludes_docker_172(monkeypatch):
    fake_sock = MagicMock()
    fake_sock.getsockname.return_value = ("172.17.0.1", 12345)
    monkeypatch.setattr(socket, "socket", lambda *a, **k: fake_sock)
    assert sync_hub_host.get_local_ip() is None


def test_get_local_ip_none_on_oserror(monkeypatch):
    def boom(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(socket, "socket", boom)
    assert sync_hub_host.get_local_ip() is None
```

- [ ] **Step 2: Lancer les tests pour vérifier qu'ils échouent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: FAIL — `AttributeError: module 'sync_hub_host' has no attribute 'read_env'` (et idem pour les autres fonctions).

- [ ] **Step 3: Implémenter les 3 helpers**

Ajouter à `ACTIONS/PYTHON/sync_hub_host.py` (après les imports) :

```python
def read_env(path: Path) -> dict:
    """Parse un .env (clé=valeur). Ignore commentaires (#) et lignes vides."""
    env = {}
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip()
    return env


def set_env_var(path: Path, key: str, value: str) -> bool:
    """Écrit key=value dans le .env. Retourne True si la valeur a changé."""
    lines = path.read_text().splitlines() if path.exists() else []
    found = False
    changed = False
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            if line != f"{key}={value}":
                lines[i] = f"{key}={value}"
                changed = True
            found = True
            break
    if not found:
        lines.append(f"{key}={value}")
        changed = True
    if changed:
        path.write_text("\n".join(lines) + "\n")
    return changed


def get_local_ip() -> str | None:
    """Détection IP locale via socket UDP vers 8.8.8.8.
    Exclut les IP en 172.x (interfaces internes Docker)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return None
    if ip.startswith("172."):
        return None  # interface interne Docker
    return ip
```

- [ ] **Step 4: Lancer les tests pour vérifier qu'ils passent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: PASS — 9 tests passent.

- [ ] **Step 5: Commit**

```bash
cd HUBapp_TEMPLATE_base
git add ACTIONS/PYTHON/sync_hub_host.py ACTIONS/PYTHON/test_sync_hub_host.py
git commit -m "feat(sync-env): helpers read_env/set_env_var/get_local_ip pour sync_hub_host"
```

---

## Task 2: Découverte (`query_hub_host`, `discover_hub_host`)

**Files:**
- Modify: `ACTIONS/PYTHON/sync_hub_host.py`
- Test: `ACTIONS/PYTHON/test_sync_hub_host.py`

**Interfaces:**
- Consumes: néant (fonctions pures)
- Produces:
  - `query_hub_host(host: str, port: str, timeout: float = 1.5) -> str | None`
  - `discover_hub_host(candidates: list[str], hub_api_port: str, timeout: float = 1.5) -> str | None`

- [ ] **Step 1: Ajouter les tests de découverte**

Ajouter à la fin de `ACTIONS/PYTHON/test_sync_hub_host.py` :

```python
# --- query_hub_host ---

def _urlopen_cm(payload: dict):
    """Construit un faux context manager pour urllib.request.urlopen."""
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode()
    cm = MagicMock()
    cm.__enter__.return_value = resp
    cm.__exit__.return_value = None
    return cm


def test_query_hub_host_returns_host(monkeypatch):
    cm = _urlopen_cm({"host": "1.2.3.4", "configured": True})
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: cm)
    assert sync_hub_host.query_hub_host("1.2.3.4", "8000") == "1.2.3.4"


def test_query_hub_host_none_on_exception(monkeypatch):
    def boom(req, timeout=None):
        raise OSError("connexion refusée")
    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert sync_hub_host.query_hub_host("1.2.3.4", "8000") is None


def test_query_hub_host_none_on_empty_host(monkeypatch):
    cm = _urlopen_cm({"host": ""})
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: cm)
    assert sync_hub_host.query_hub_host("1.2.3.4", "8000") is None


# --- discover_hub_host ---

def test_discover_returns_first_responding(monkeypatch):
    answers = {"9.9.9.9": None, "localhost": "1.2.3.4", "127.0.0.1": "1.2.3.4"}
    def fake_query(host, port, timeout=1.5):
        return answers.get(host)
    monkeypatch.setattr(sync_hub_host, "query_hub_host", fake_query)
    result = sync_hub_host.discover_hub_host(["9.9.9.9", "localhost", "127.0.0.1"], "8000")
    assert result == "1.2.3.4"


def test_discover_returns_none_all_fail(monkeypatch):
    monkeypatch.setattr(sync_hub_host, "query_hub_host", lambda h, p, t=1.5: None)
    assert sync_hub_host.discover_hub_host(["9.9.9.9", "localhost"], "8000") is None


def test_discover_skips_empty_candidates(monkeypatch):
    seen = []
    def fake_query(host, port, timeout=1.5):
        seen.append(host)
        return None
    monkeypatch.setattr(sync_hub_host, "query_hub_host", fake_query)
    sync_hub_host.discover_hub_host(["", "  ", "localhost", None], "8000")
    assert seen == ["localhost"]  # les vides/None sont skippés
```

- [ ] **Step 2: Lancer les tests pour vérifier qu'ils échouent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: FAIL — les 6 nouveaux tests échouent (`AttributeError: ... has no attribute 'query_hub_host'`).

- [ ] **Step 3: Implémenter la découverte**

Ajouter à `ACTIONS/PYTHON/sync_hub_host.py` (après `get_local_ip`) :

```python
def query_hub_host(host: str, port: str, timeout: float = 1.5) -> str | None:
    """GET http://{host}:{port}/api/config/hub-host → retourne le champ 'host', ou None."""
    url = f"http://{host}:{port}/api/config/hub-host"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        host_val = data.get("host")
        if isinstance(host_val, str) and host_val.strip():
            return host_val.strip()
        return None
    except Exception:
        return None


def discover_hub_host(candidates: list[str], hub_api_port: str, timeout: float = 1.5) -> str | None:
    """Itère les candidats dans l'ordre, retourne le 1er 'host' non-None. None si tous injoignables."""
    for host in candidates:
        if not host or not host.strip():
            continue
        result = query_hub_host(host.strip(), hub_api_port, timeout)
        if result:
            return result
    return None
```

- [ ] **Step 4: Lancer les tests pour vérifier qu'ils passent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: PASS — 15 tests au total.

- [ ] **Step 5: Commit**

```bash
cd HUBapp_TEMPLATE_base
git add ACTIONS/PYTHON/sync_hub_host.py ACTIONS/PYTHON/test_sync_hub_host.py
git commit -m "feat(sync-env): query_hub_host + discover_hub_host (découverte via /api/config/hub-host)"
```

---

## Task 3: CLI `main()` (modes `--quiet`, `--hub-host`, interactif)

**Files:**
- Modify: `ACTIONS/PYTHON/sync_hub_host.py`
- Test: `ACTIONS/PYTHON/test_sync_hub_host.py`

**Interfaces:**
- Consumes: `read_env`, `set_env_var`, `get_local_ip`, `discover_hub_host` (Tasks 1-2)
- Produces: `main(argv: list[str] | None = None) -> int` + bloc `if __name__ == "__main__"`

Comportement attendu (voir spec §4.1, §5) :
- `--hub-host X` : écrit directement (si différent), saute la découverte.
- `--quiet` : silence total si rien ne change / si injoignable ; exit 0 toujours.
- mode interactif : prompt si injoignable ; `EOFError` (non-TTY) → exit 1 avec message.

- [ ] **Step 1: Ajouter les imports nécessaires au test et les tests de main**

Ajouter `import argparse` et `import sys` en haut de `ACTIONS/PYTHON/sync_hub_host.py` (sera utilisé par main, on l'ajoute maintenant pour que le test qui importe le module ne casse pas).

Ajouter à la fin de `ACTIONS/PYTHON/test_sync_hub_host.py` :

```python
# --- main ---

def _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9", hub_api_port="8000"):
    """Pointe sync_hub_host.ENV_PATH vers un .env temporaire."""
    env_file = tmp_path / ".env"
    env_file.write_text(f"HUB_HOST={hub_host}\nHUB_API_PORT={hub_api_port}\n")
    monkeypatch.setattr(sync_hub_host, "ENV_PATH", env_file)
    return env_file


def test_main_quiet_updates_when_changed(monkeypatch, tmp_path, capsys):
    env_file = _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda c, p, t=1.5: "1.2.3.4")
    rc = sync_hub_host.main(["--quiet"])
    assert rc == 0
    assert "HUB_HOST=1.2.3.4" in env_file.read_text()
    assert "1.2.3.4" in capsys.readouterr().out


def test_main_quiet_silent_when_same(monkeypatch, tmp_path, capsys):
    env_file = _patch_env(monkeypatch, tmp_path, hub_host="1.2.3.4")
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda c, p, t=1.5: "1.2.3.4")
    rc = sync_hub_host.main(["--quiet"])
    assert rc == 0
    assert capsys.readouterr().out == ""  # silence total
    assert env_file.read_text() == "HUB_HOST=1.2.3.4\nHUB_API_PORT=8000\n"  # inchangé


def test_main_quiet_silent_when_unreachable(monkeypatch, tmp_path, capsys):
    env_file = _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda c, p, t=1.5: None)
    rc = sync_hub_host.main(["--quiet"])
    assert rc == 0
    assert capsys.readouterr().out == ""  # silence, garde current
    assert "HUB_HOST=9.9.9.9" in env_file.read_text()  # inchangé


def test_main_hub_host_flag_writes_directly(monkeypatch, tmp_path, capsys):
    env_file = _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    called = []
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda *a, **k: called.append(1) or "should-not-happen")
    rc = sync_hub_host.main(["--hub-host", "5.5.5.5"])
    assert rc == 0
    assert called == []  # découverte jamais appelée
    assert "HUB_HOST=5.5.5.5" in env_file.read_text()


def test_main_interactive_prompts_on_failure(monkeypatch, tmp_path, capsys):
    env_file = _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda c, p, t=1.5: None)
    monkeypatch.setattr("builtins.input", lambda prompt="": "5.6.7.8")
    rc = sync_hub_host.main([])  # mode interactif (pas de --quiet)
    assert rc == 0
    assert "HUB_HOST=5.6.7.8" in env_file.read_text()
    assert "5.6.7.8" in capsys.readouterr().out


def test_main_interactive_eoferror_returns_1(monkeypatch, tmp_path, capsys):
    _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", lambda c, p, t=1.5: None)
    def boom(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", boom)
    rc = sync_hub_host.main([])  # mode interactif sans TTY
    assert rc == 1
    assert "TTY" in capsys.readouterr().out


def test_main_builds_candidate_order(monkeypatch, tmp_path):
    """Vérifie l'ordre des candidats : current, localhost, 127.0.0.1, local_ip, host.docker.internal."""
    _patch_env(monkeypatch, tmp_path, hub_host="9.9.9.9")
    monkeypatch.setattr(sync_hub_host, "get_local_ip", lambda: "192.168.1.50")
    seen = []
    def fake_discover(candidates, port, timeout=1.5):
        seen.extend(candidates)
        return None
    monkeypatch.setattr(sync_hub_host, "discover_hub_host", fake_discover)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")  # Entrée = garder current
    sync_hub_host.main([])
    assert seen == ["9.9.9.9", "localhost", "127.0.0.1", "192.168.1.50", "host.docker.internal"]
```

- [ ] **Step 2: Lancer les tests pour vérifier qu'ils échouent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: FAIL — les 7 nouveaux tests échouent (`AttributeError: ... has no attribute 'main'`).

- [ ] **Step 3: Implémenter `main()` + bloc d'exécution**

Ajouter à la fin de `ACTIONS/PYTHON/sync_hub_host.py` :

```python
def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Découverte/synchronisation de l'IP du Hub via GET /api/config/hub-host."
    )
    parser.add_argument("--quiet", action="store_true",
                        help="mode silencieux non-bloquant (utilisé par sync-env)")
    parser.add_argument("--hub-host", default=None,
                        help="force l'IP/hostname ; saute la découverte")
    args = parser.parse_args(argv)

    env = read_env(ENV_PATH)
    hub_api_port = (env.get("HUB_API_PORT") or "8000").strip() or "8000"
    current = (env.get("HUB_HOST") or "").strip()

    # --- Override explicite : écriture directe, découverte sautée ---
    if args.hub_host is not None:
        new = args.hub_host.strip()
        if new and new != current:
            set_env_var(ENV_PATH, "HUB_HOST", new)
            print(f"🔄 HUB_HOST forcé: {current or '(vide)'} → {new}")
        elif not args.quiet:
            print(f"✅ HUB_HOST déjà à jour ({new})")
        return 0

    # --- Découverte via candidats ordonnés ---
    local_ip = get_local_ip()
    raw_candidates = [current, "localhost", "127.0.0.1", local_ip, "host.docker.internal"]
    seen: set[str] = set()
    candidates: list[str] = []
    for c in raw_candidates:
        if c and c.strip() and c not in seen:
            seen.add(c)
            candidates.append(c)

    discovered = discover_hub_host(candidates, hub_api_port)

    if discovered:
        if discovered != current:
            set_env_var(ENV_PATH, "HUB_HOST", discovered)
            print(f"🔄 HUB_HOST mis à jour: {current or '(vide)'} → {discovered}")
        elif not args.quiet:
            print(f"✅ HUB_HOST déjà à jour ({discovered})")
        return 0

    # --- Hub injoignable ---
    if args.quiet:
        return 0  # silence, on garde current

    # mode interactif : prompt de secours
    try:
        saisie = input(
            f"❌ Hub injoignable via {candidates}. "
            f"Saisissez la nouvelle IP/hostname (Entrée = garder '{current}', Ctrl+C = annuler) : "
        ).strip()
    except EOFError:
        print("❌ Pas de TTY interactif. Relancez avec : make sync-hub-host HUB_HOST=<ip>")
        return 1
    if saisie and saisie != current:
        set_env_var(ENV_PATH, "HUB_HOST", saisie)
        print(f"🔄 HUB_HOST mis à jour: {current or '(vide)'} → {saisie}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
```

- [ ] **Step 4: Lancer les tests pour vérifier qu'ils passent**

Run: `cd HUBapp_TEMPLATE_base && python3 -m pytest ACTIONS/PYTHON/test_sync_hub_host.py -v`
Expected: PASS — 22 tests au total.

- [ ] **Step 5: Commit**

```bash
cd HUBapp_TEMPLATE_base
git add ACTIONS/PYTHON/sync_hub_host.py ACTIONS/PYTHON/test_sync_hub_host.py
git commit -m "feat(sync-env): CLI main() de sync_hub_host (--quiet, --hub-host, interactif)"
```

---

## Task 4: Intégration Makefile (cible `sync-hub-host` + `sync-env` + `.PHONY`)

**Files:**
- Modify: `Makefile` (lignes `.PHONY` L.20, cible `sync-env` L.36-61, ajout cible `sync-hub-host`)

Pas de TDD unitaire (configuration make) — vérifications par `make help`, `make -n`, `grep`.

- [ ] **Step 1: Compléter la ligne `.PHONY`**

Dans `Makefile`, remplacer la ligne 20 :

```makefile
.PHONY: help dev up-dev build up down down-dev restart logs test lint clean refresh-design-seed sync-hub-tooling sync-hub-tooling-check
```

par :

```makefile
.PHONY: help sync-env sync-hub-host ssl dev up-dev build up down down-dev \
        restart restart-api restart-frontend logs logs-api logs-db \
        test test-cov test-docker test-docker-cov health health-detailed version \
        db-shell clean clean-all init ai-index bump-patch bump-minor bump-major \
        refresh-design-seed sync-hub-tooling sync-hub-tooling-check
```

- [ ] **Step 2: Ajouter l'appel à `sync_hub_host.py --quiet` en première étape de `sync-env`**

Dans `Makefile`, la cible `sync-env` commence actuellement à la ligne 36 par :
```makefile
sync-env: ## Allouer les ports via le Hub si absents, puis synchroniser FRONTEND_HTTPS_PORT et APP_VERSION
	@python3 ACTIONS/PYTHON/allocate_ports.py || { echo "❌ Allocation des ports échouée"; exit 1; }
```

Insérer **avant** la ligne `@python3 ACTIONS/PYTHON/allocate_ports.py` une nouvelle première ligne :

```makefile
sync-env: ## Allouer les ports via le Hub si absents, puis synchroniser FRONTEND_HTTPS_PORT et APP_VERSION
	@python3 ACTIONS/PYTHON/sync_hub_host.py --quiet
	@python3 ACTIONS/PYTHON/allocate_ports.py || { echo "❌ Allocation des ports échouée"; exit 1; }
```

(le reste de la cible — synchro FRONTEND_HTTPS_PORT et APP_VERSION — est inchangé).

- [ ] **Step 3: Ajouter la cible `sync-hub-host`**

Dans `Makefile`, juste **après** la cible `sync-env` (avant la cible `ssl:`), ajouter :

```makefile
sync-hub-host: ## Synchroniser l'IP du Hub (découverte auto, ou make sync-hub-host HUB_HOST=x.x.x.x)
ifeq ($(origin HUB_HOST),command line)
	@python3 ACTIONS/PYTHON/sync_hub_host.py --hub-host $(HUB_HOST)
else
	@python3 ACTIONS/PYTHON/sync_hub_host.py
endif
```

- [ ] **Step 4: Vérifier l'intégration**

Run: `cd HUBapp_TEMPLATE_base && make help`
Expected: la liste contient `sync-hub-host` avec son aide.

Run: `cd HUBapp_TEMPLATE_base && make -n sync-env`
Expected: la **première** ligne de commande affichée est `python3 ACTIONS/PYTHON/sync_hub_host.py --quiet`, suivie de `python3 ACTIONS/PYTHON/allocate_ports.py ...`.

Run: `cd HUBapp_TEMPLATE_base && grep -E '^\.PHONY:' Makefile`
Expected: la ligne `.PHONY` contient `sync-hub-host` et `sync-env`.

Run: `cd HUBapp_TEMPLATE_base && make -n sync-hub-host HUB_HOST=1.2.3.4`
Expected: affiche `python3 ACTIONS/PYTHON/sync_hub_host.py --hub-host 1.2.3.4` (branche `command line`).

Run: `cd HUBapp_TEMPLATE_base && make -n sync-hub-host`
Expected: affiche `python3 ACTIONS/PYTHON/sync_hub_host.py` (branche par défaut).

- [ ] **Step 5: Test fonctionnel (si un `.env` existe)**

Si un `.env` est présent (sinon, créer un `.env` temporaire depuis `.env.example` pour le test) :

```bash
cd HUBapp_TEMPLATE_base
cp -n .env.example .env 2>/dev/null || true
make sync-env
```

Expected: pas d'erreur fatale. Si le Hub est joignable, un message `🔄 HUB_HOST mis à jour: ...` ou `✅ HUB_HOST déjà à jour` peut apparaître ; si le Hub est injoignable, silence (mode `--quiet`), `.env` inchangé.

⚠️ Ne pas committer le `.env` (gitignored). Si créé pour le test, le supprimer ou le laisser non-suivi.

- [ ] **Step 6: Commit**

```bash
cd HUBapp_TEMPLATE_base
git add Makefile
git commit -m "feat(make): cible sync-hub-host + intégration découverte IP dans sync-env + .PHONY complet"
```

---

## Task 5: Documentation + release (`.env.example`, `README.md`, `CHANGELOG.md`, `VERSION`)

**Files:**
- Modify: `.env.example` (section `HUB_HOST`)
- Modify: `README.md` (ajout section procédure)
- Modify: `CHANGELOG.md` (entrée `## [2.11.0]`)
- Modify: `VERSION` (`2.10.0` → `2.11.0`)

Cette tâche déclenche la release gate `release-on-main` au push.

- [ ] **Step 1: Documenter la synchro dans `.env.example`**

Dans `.env.example`, remplacer le bloc commenté au-dessus de `HUB_HOST=192.168.1.126` :

```
# === HUB ===
# IP/hostname du serveur Hub
HUB_HOST=192.168.1.126
```

par :

```
# === HUB ===
# IP/hostname du serveur Hub.
# Synchronisée automatiquement par `make sync-env` (découverte via GET /api/config/hub-host).
# Forçage manuel : `make sync-hub-host` (guidé interactif) ou `make sync-hub-host HUB_HOST=x.x.x.x`.
HUB_HOST=192.168.1.126
```

- [ ] **Step 2: Ajouter la section procédure dans `README.md`**

Insérer (après la section existante sur `sync-env` ou les ports, ou en fin de fichier avant la licence) une nouvelle section :

```markdown
## Changement d'IP du serveur (Hub + apps sur le même serveur)

Quand le serveur change d'IP, `make sync-env` (donc `make up` / `make dev` / `make build`)
découvre et met à jour `HUB_HOST` automatiquement via l'endpoint `GET /api/config/hub-host`
du Hub. En cas d'échec (Hub arrêté), la valeur courante est conservée silencieusement.

Pour gérer explicitement un changement d'IP :

```bash
make sync-hub-host                       # découverte auto + prompt de secours si Hub injoignable
make sync-hub-host HUB_HOST=192.168.1.200  # force une IP précise (CI/scripts, multi-serveur)
make up                                  # redémarre avec la nouvelle IP
```

**Multi-serveur** (app sur un autre serveur que le Hub) : la découverte inclut toujours l'ancien
`HUB_HOST` comme candidat, donc une app distante reste stable tant que le Hub distant répond.
Si le Hub distant déménage, utilisez `make sync-hub-host HUB_HOST=<nouvelle IP du Hub>`.
```

- [ ] **Step 3: Ajouter l'entrée CHANGELOG**

En haut de `CHANGELOG.md` (juste après le préambule Keep a Changelog, avant `## [2.10.0]`), insérer :

```markdown
## [2.11.0] — <date du jour>

### 🔄 sync-env — découverte automatique de l'IP du Hub

- **Ajouté** : `make sync-env` découvre et met à jour `HUB_HOST` automatiquement via `GET /api/config/hub-host` du Hub (candidats ordonnés : `HUB_HOST` courant, `localhost`, `127.0.0.1`, IP locale, `host.docker.internal`). Évite l'édition manuelle du `.env` quand le serveur change d'IP.
- **Ajouté** : nouvelle cible `make sync-hub-host` pour gérer explicitement un changement d'IP (découverte auto + prompt interactif de secours, ou `make sync-hub-host HUB_HOST=x.x.x.x` pour forcer / CI / multi-serveur).
- **Ajouté** : script `ACTIONS/PYTHON/sync_hub_host.py` (stdlib uniquement) + tests `ACTIONS/PYTHON/test_sync_hub_host.py`.
- **Corrigé** : `.PHONY` du Makefile complété (13→toutes les cibles documentées).
- **Sécurité** : `sync-env` reste non-bloquant — si le Hub est injoignable, il conserve `HUB_HOST` courant en silence (jamais de prompt intempestif sur `make up`).

```

Remplacer `<date du jour>` par la date réelle du push (ex: `12 août 2026`).

- [ ] **Step 4: Bumper `VERSION`**

Remplacer le contenu de `VERSION` :

```
2.11.0
```

- [ ] **Step 5: Resynchroniser `APP_VERSION` dans le `.env` (si présent)**

Run: `cd HUBapp_TEMPLATE_base && make sync-env`
Expected: la dernière ligne affiche `🏷️ Version synchronisée: 2.11.0`. Vérifier que `.env` contient `APP_VERSION=2.11.0` (géré par l'étape existante de `sync-env`).

- [ ] **Step 6: Vérifier la cohérence version (release-sync)**

Run: `cd HUBapp_TEMPLATE_base && grep -rn "2.10.0" VERSION CHANGELOG.md package.json backend/ frontend/ 2>/dev/null | grep -v node_modules`
Expected: aucune occurrence de `2.10.0` restante comme version courante dans les fichiers versionnés (le CHANGELOG peut mentionner `2.10.0` comme entrée historique — c'est normal). Si une occurrence parasite apparaît, la corriger.

- [ ] **Step 7: Commit (release)**

```bash
cd HUBapp_TEMPLATE_base
git add .env.example README.md CHANGELOG.md VERSION
git commit -m "release: 2.11.0 — découverte auto IP du Hub via sync-env + cible sync-hub-host"
```

- [ ] **Step 8: Push (release gate `release-on-main`)**

⚠️ Avant le push, appliquer la skill `release-on-main` : vérifier le bump (feat → minor : 2.10.0 → 2.11.0 ✓), confirmer l'entrée CHANGELOG, puis merger `feat/sync-env-hub-host` vers `main` et pusher.

```bash
cd HUBapp_TEMPLATE_base
git checkout main
git merge --no-ff feat/sync-env-hub-host
git push origin main
```

Au niveau du méta-repo POULIDOR, mettre à jour le pointeur du sous-module `HUBapp_TEMPLATE_base` vers le nouveau commit, puis committer + pousser le méta-repo (release gate du méta-repo si nécessaire — cf. skill `release-on-main`).

---

## Self-Review (post-rédaction)

**1. Spec coverage :**
- §2 Objectifs → auto-réparation (Task 4 sync-env), action guidée (Task 4 sync-hub-host), override non-interactif (Task 4 `HUB_HOST=`), robustesse (Task 3 `--quiet`), stabilité multi-serveur (Task 3 candidat #1 = current), propreté .PHONY (Task 4 Step 1). ✓
- §4.1 script + fonctions → Tasks 1-3. ✓
- §4.2 ordre candidats + timeout 1.5s → Task 3 (`test_main_builds_candidate_order`) + Task 2 (signature timeout=1.5). ✓
- §4.3 intégration sync-env ordre ①→②→③→④ → Task 4 Step 2. ✓
- §4.4 cible sync-hub-host + `$(origin HUB_HOST)` → Task 4 Step 3. ✓
- §5 tableaux comportementaux → Task 3 tests (quiet changed/same/unreachable, hub-host flag, interactive prompt, EOFError). ✓
- §6 garde-fou multi-serveur → Task 3 (candidat #1 = current, test `test_main_quiet_silent_when_same`). ✓
- §7 variables touchées/préservées → Task 3 ne touche que HUB_HOST. ✓
- §8 surface de changement → Tasks 1-5 couvrent tous les fichiers. ✓
- §9 tests → Task 1 (9), Task 2 (6), Task 3 (7) = 22 tests. ✓
- §10 considérations (EOFError) → Task 3 `test_main_interactive_eoferror_returns_1`. ✓
- §11 release (bump 2.11.0) → Task 5. ✓

**2. Placeholder scan :** `<date du jour>` (Task 5 Step 3) est explicité (« remplacer par la date réelle »). Pas de TBD/TODO. Tous les blocs de code sont complets.

**3. Type consistency :** `set_env_var -> bool`, `discover_hub_host(candidates, hub_api_port, timeout=1.5)`, `query_hub_host(host, port, timeout=1.5)`, `main(argv) -> int` — signatures cohérentes entre les tasks et les tests. Le nom `sync_hub_host` (module) et `discover_hub_host`/`query_hub_host` (fonctions) sont stables. ✓

Aucun écart détecté. Plan prêt.
