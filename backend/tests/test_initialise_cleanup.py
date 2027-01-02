"""INITIALISE nettoie l'app générée (gabarit 2.47.0, portail de preuve CI).

L'app générée héritait de fichiers du gabarit qui n'ont pas à y vivre :
`ACTIONS/PYTHON/tests/test_init_*.py` (tests du scaffold lui-même, morts une
fois INITIALISE auto-supprimé) et des fichiers ignorés copiés par mégarde
(`.superpowers/`, `ssl/openssl.cnf`, `.opencode/package*.json`).
`_cleanup_generated(root)` les retire en fin d'initialisation.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# INITIALISE.py est absent de l'image api et de toute app générée
# (auto-supprimé en fin de scaffold) : test repo-only.
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts/build_manifest.py").is_file(),
    reason="scripts/build_manifest.py absent : gabarit seulement (INITIALISE.py subsiste dans les apps héritées)",
)


def load_initialise():
    """Charge INITIALISE.py par chemin (il n'est pas importable en module)."""
    spec = importlib.util.spec_from_file_location(
        "gabarit_initialise", ROOT / "ACTIONS/PYTHON/INITIALISE.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FORBIDDEN = ["ACTIONS/PYTHON/tests/test_init_auto.py", ".superpowers/x.md",
             "ssl/openssl.cnf", ".opencode/package.json", ".opencode/package-lock.json"]


def test_cleanup_generated_removes_forbidden_paths(tmp_path):
    mod = load_initialise()
    for rel in FORBIDDEN + ["ACTIONS/PYTHON/tests/test_allocate_ports.py", "ssl/.gitkeep"]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    removed = mod._cleanup_generated(tmp_path)
    assert sorted(removed) == sorted(FORBIDDEN)
    assert (tmp_path / "ACTIONS/PYTHON/tests/test_allocate_ports.py").exists()
    assert (tmp_path / "ssl/.gitkeep").exists()


def test_cleanup_generated_is_noop_on_clean_tree(tmp_path):
    mod = load_initialise()
    (tmp_path / "ACTIONS/PYTHON/tests").mkdir(parents=True)
    assert mod._cleanup_generated(tmp_path) == []
