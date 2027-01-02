# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""INITIALISE applique le manifeste : l'app générée contient exactement les fichiers prévus.

`template-manifest.yaml` (gabarit R2) classe chaque fichier suivi du gabarit.
`_apply_manifest(root)` retire de l'app générée tout ce qui n'est ni livré (classe ≠
GABARIT_ONLY) ni généré (`generated_only`) : fins de rsync sauvage, fichiers ignorés
copiés depuis un poste de développement, emballages GABARIT_ONLY. `.env` et `.git` sont
toujours épargnés ; sans manifeste, no-op. INITIALISE reste stdlib : lecture par regex,
jamais `import yaml` (le manifeste est produit par `scripts/build_manifest.py`).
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


MANIFEST = ('version: "0.0.1"\nrules: []\n'
            'generated_only: ["ACTIONS/PYTHON/_common.py"]\n'
            'files:\n  - {path: "Makefile", class: COPY}\n'
            '  - {path: "scripts/build_manifest.py", class: GABARIT_ONLY}\n')


def _touch(root: Path, *rels: str) -> None:
    for rel in rels:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")


def test_apply_manifest_removes_unlisted_files(tmp_path):
    mod = load_initialise()
    (tmp_path / "template-manifest.yaml").write_text(MANIFEST)
    for rel in ("Makefile", "ACTIONS/PYTHON/_common.py", ".env", ".git/config",
                "scripts/build_manifest.py", "junk.txt", "docs/x.md"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    removed = mod._apply_manifest(tmp_path)
    assert removed == ["docs/x.md", "junk.txt", "scripts/build_manifest.py"]
    for rel in ("Makefile", "ACTIONS/PYTHON/_common.py", ".env", ".git/config", "template-manifest.yaml"):
        assert (tmp_path / rel).exists(), rel
    assert not (tmp_path / "docs").exists() and not (tmp_path / "scripts").exists()   # dossiers vides retirés


def test_apply_manifest_is_noop_without_manifest(tmp_path):
    (tmp_path / "junk.txt").write_text("x")
    assert load_initialise()._apply_manifest(tmp_path) == []
    assert (tmp_path / "junk.txt").exists()


def test_apply_manifest_reads_block_style_whatever_the_key_order(tmp_path):
    """Même manifeste tel que PyYAML l'écrit en style bloc (clés triées : `class` avant
    `path`, scalaires non quotés) — le parseur regex ne doit dépendre d'aucun style."""
    yaml = pytest.importorskip("yaml")
    mod = load_initialise()
    (tmp_path / "template-manifest.yaml").write_text(yaml.safe_dump({
        "version": "0.0.1",
        "rules": [{"glob": "**", "class": "COPY"}],
        "generated_only": ["ACTIONS/PYTHON/_common.py", "LICENSE.md"],
        "files": [
            {"path": "Makefile", "class": "COPY", "sha256": "ab12"},
            {"path": "scripts/build_manifest.py", "class": "GABARIT_ONLY"},
        ],
    }, sort_keys=True), encoding="utf-8")
    _touch(tmp_path, "Makefile", "ACTIONS/PYTHON/_common.py", "LICENSE.md",
           "scripts/build_manifest.py", "junk.txt")
    assert mod._apply_manifest(tmp_path) == ["junk.txt", "scripts/build_manifest.py"]


def test_apply_manifest_spares_env_and_git_whatever_their_shape(tmp_path):
    """`.env` et `.git` sont épargnés en toutes formes (dossier, fichier de worktree ou de
    sous-module) ; les autres fichiers de configuration, eux, sont retirés s'ils ne sont
    pas listés."""
    mod = load_initialise()
    (tmp_path / "template-manifest.yaml").write_text(MANIFEST)
    _touch(tmp_path, "Makefile", ".env", ".env.example", ".git")          # .git = fichier (worktree)
    assert mod._apply_manifest(tmp_path) == [".env.example"]
    assert (tmp_path / ".git").read_text(encoding="utf-8") == "x"

    (tmp_path / ".git").unlink()
    _touch(tmp_path, ".git/config", ".git/objects/ab/cdef", ".env.local")
    assert mod._apply_manifest(tmp_path) == [".env.local"]
    assert (tmp_path / ".git/config").is_file() and (tmp_path / ".git/objects/ab/cdef").is_file()


def test_apply_manifest_never_follows_directory_symlinks(tmp_path):
    """Un lien vers un dossier extérieur est retiré (le lien) sans jamais toucher sa cible."""
    mod = load_initialise()
    root, target = tmp_path / "root", tmp_path / "cible"
    root.mkdir()
    (root / "template-manifest.yaml").write_text(MANIFEST)
    (target / "sous-dossier").mkdir(parents=True)
    (target / "sous-dossier" / "a-garder.txt").write_text("vivant", encoding="utf-8")
    (root / "lien").symlink_to(target, target_is_directory=True)
    (root / "Makefile").write_text("x", encoding="utf-8")

    assert mod._apply_manifest(root) == ["lien"]
    assert not (root / "lien").is_symlink()
    assert (target / "sous-dossier" / "a-garder.txt").read_text(encoding="utf-8") == "vivant"


def test_apply_manifest_keeps_every_file_of_the_real_gabarit(tmp_path):
    """Oracle PyYAML sur le manifeste committé : une app qui contient exactement les
    fichiers livrés (≠ GABARIT_ONLY) et générés ne perd rien ; seul un intrus part."""
    manifest = ROOT / "template-manifest.yaml"
    if not manifest.is_file():
        pytest.skip("template-manifest.yaml absent (gabarit < 2.48)")
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    expected = {f["path"] for f in doc["files"] if f["class"] != "GABARIT_ONLY"}
    expected |= set(doc["generated_only"]) | {"template-manifest.yaml", ".env"}
    assert len(expected) > 100, "manifeste du gabarit attendu"

    mod = load_initialise()
    _touch(tmp_path, *sorted(expected), "intrus.txt", "frontend/node_modules/.package-lock.json")
    (tmp_path / "template-manifest.yaml").write_bytes(manifest.read_bytes())   # après le seeding
    removed = mod._apply_manifest(tmp_path)
    assert removed == ["frontend/node_modules/.package-lock.json", "intrus.txt"]
    missing = sorted(rel for rel in expected if not (tmp_path / rel).is_file())
    assert not missing, f"retirés à tort : {missing}"


def test_main_applies_manifest_after_cleanup():
    """`main()` applique le manifeste juste après `_cleanup_generated`, en fin de scaffold."""
    src = (ROOT / "ACTIONS/PYTHON/INITIALISE.py").read_text(encoding="utf-8")
    main = src[src.rindex("\ndef main():"):]
    cleanup = main.find("_cleanup_generated(root)")
    apply_manifest = main.find("_apply_manifest(root)")
    assert cleanup != -1, "nettoyage des fichiers générés absent de main()"
    assert apply_manifest != -1, "_apply_manifest n'est pas appelé par main()"
    assert cleanup < apply_manifest, "_apply_manifest doit suivre _cleanup_generated"


def test_apply_manifest_is_noop_in_a_committed_repo(tmp_path):
    """Re-run d'INITIALISE dans un dépôt existant : `_apply_manifest` ne doit RIEN
    retirer (app.mk, docker-compose.override.yml, hooks de build, code métier,
    sauvegardes… sont « possédés par l'app »). Garde : no-op dès que la racine est
    un dépôt git commité ; la copie fraîche de create_app.sh n'a pas de HEAD."""
    import subprocess
    mod = load_initialise()
    (tmp_path / "template-manifest.yaml").write_text(MANIFEST)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for rel in ("junk.txt", "app.mk", "docker-compose.override.yml", "backups/dump.sql"):
        p = tmp_path / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text("x")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "i"], check=True)
    assert mod._apply_manifest(tmp_path) == []
    for rel in ("junk.txt", "app.mk", "docker-compose.override.yml", "backups/dump.sql"):
        assert (tmp_path / rel).exists(), f"{rel} retiré d'un dépôt existant"


def test_apply_manifest_applies_to_fresh_dir_inside_another_repo(tmp_path):
    """`APPS/<slug>` du parc est un dossier gitigné PLACÉ DANS le méta-repo : ce n'est
    pas une app commitée — le manifeste doit s'appliquer (sinon les ignorés du gabarit
    copiés par rsync restent dans l'app neuve)."""
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "x").write_text("x")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "i"], check=True)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "template-manifest.yaml").write_text(MANIFEST)
    (sub / "junk.txt").write_text("x")
    assert load_initialise()._apply_manifest(sub) == ["junk.txt"]
