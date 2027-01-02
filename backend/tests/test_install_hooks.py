"""`scripts/install-hooks.sh` robuste (gabarit 2.47.0, portail de preuve CI).

Le répertoire des hooks est résolu par `git rev-parse --git-path hooks` : le
répertoire COMMUN du dépôt, là où Git exécute les hooks, que `.git` soit un
dossier (dépôt simple) ou un fichier (worktree lié, sous-module). L'ancien
script testait `[ -d .git ]` et écrivait à côté du fichier `.git` : hook
`pre-commit` jamais installé (ou périmé) dans les worktrees.
"""
import filecmp
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC_HOOK = ROOT / "scripts/git-hooks/pre-commit"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None
    or shutil.which("bash") is None
    or not (ROOT / "scripts/install-hooks.sh").is_file(),
    reason="git/bash absent ou scripts/install-hooks.sh absent de cet hôte (conteneur api) — test repo-only",
)

# Dépôts factices jetables : l'identité de commit ne dépend ni de la station
# ni du runner CI (jamais configurée sur ce dernier).
_GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid"]


def _install(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(repo / "scripts/install-hooks.sh")],
                          cwd=repo, capture_output=True, text=True)


def _hooks_path(repo: Path, sub: str = "") -> Path:
    out = subprocess.run(["git", "rev-parse", "--git-path", "hooks"], cwd=repo / sub,
                         capture_output=True, text=True, check=True).stdout.strip()
    return (repo / sub / out).resolve()


def _seed(repo: Path) -> None:
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/install-hooks.sh", repo / "scripts/install-hooks.sh")
    shutil.copytree(ROOT / "scripts/git-hooks", repo / "scripts/git-hooks")


def test_installs_in_plain_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)]); _seed(tmp_path)
    r = _install(tmp_path)
    assert r.returncode == 0, r.stderr
    assert filecmp.cmp(_hooks_path(tmp_path) / "pre-commit", SRC_HOOK, shallow=False)


def test_installs_in_worktree_where_git_is_a_file(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)]); _seed(tmp_path)
    subprocess.run(_GIT + ["-C", str(tmp_path), "commit", "-q", "--allow-empty", "-m", "i"],
                   check=True)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(tmp_path), "worktree", "add", "-q", str(wt)],
                   check=True)
    assert (wt / ".git").is_file()
    # Le commit est vide : `scripts/` (non suivi) n'est pas dans le worktree.
    _seed(wt)
    r = _install(wt)
    assert r.returncode == 0, r.stderr
    # Le hook va dans le répertoire commun du dépôt, jamais à côté du fichier `.git`.
    assert filecmp.cmp(_hooks_path(tmp_path) / "pre-commit", SRC_HOOK, shallow=False)
    assert not (wt / ".git" / "hooks").exists()


def test_reinstall_overwrites_stale_hook(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)]); _seed(tmp_path)
    stale = _hooks_path(tmp_path) / "pre-commit"; stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("#!/bin/sh\nexit 1\n")
    r = _install(tmp_path)
    assert r.returncode == 0 and "écrasée" in r.stdout
    assert filecmp.cmp(stale, SRC_HOOK, shallow=False)


def test_fails_cleanly_outside_git(tmp_path):
    _seed(tmp_path)
    assert _install(tmp_path).returncode == 1
