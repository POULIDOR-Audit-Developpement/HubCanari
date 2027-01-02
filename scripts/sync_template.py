#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)
"""sync-template : état (`--check`, lecture seule) et mise à niveau (`--apply`) d'une app
face au gabarit `HUBapp_TEMPLATE_base` (spec « copies pures » §7.1).

Livré à toute app (classé COPY) : stdlib + PyYAML uniquement, aucun import du socle,
aucun chemin du parc codé en dur — le gabarit vient de `HUBTEMPLATE_DIR` (tout dossier
portant manifeste et VERSION, un checkout renommé compris) ou de la remontée depuis l'app
(`find_gabarit`, qui exige le nom). L'app est comparée au gabarit à travers deux lectures
du manifeste : celle du gabarit dit ce qu'il livre (fichiers, classes, stratégies de
fusion), la copie portée par l'app dit ce qu'elle a reçu — `version` (le pin) et, par
COPY, le sha256 de la version d'origine. `--check` ne s'en sert qu'en mémoire : il ne
écrit rien, ni dans l'app ni dans le dépôt du gabarit. Jamais d'écriture à travers un lien
symbolique ; une fusion 3 voies propre conserve la spécificité de l'app et n'est pas « à
niveau » (pin non avancé) ; le gabarit lui-même se reconnaît à `scripts/build_manifest.py`.
Messages en français.

    python3 scripts/sync_template.py --check            # make sync-template
    python3 scripts/sync_template.py --apply            # make sync-template-apply
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from itertools import product
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover — message clair dans load_manifest
    yaml = None

MANIFEST_NAME = "template-manifest.yaml"
VERSION_FILE = "VERSION"
ENV_GABARIT_DIR = "HUBTEMPLATE_DIR"
GABARIT_DIRNAME = "HUBapp_TEMPLATE_base"
# Remontée depuis le parent d'`app_root` : APPS/<app> (2 niveaux), et le worktree d'un
# agent, APPS/<app>/.worktrees/_agents/<branche> (5 niveaux).
WALK_UP_PARENTS = 6

# Le gabarit lui-même : `scripts/build_manifest.py` à la racine (GABARIT_ONLY, jamais livré
# à une app) — lancé depuis lui, il n'a rien à synchroniser. PAS `ACTIONS/PYTHON/INITIALISE.py` :
# 28 apps du parc portent encore ce reliquat pré-R1, qui ne dit rien de la nature du dépôt.
GABARIT_MARKER = "scripts/build_manifest.py"
GABARIT_MESSAGE = "c'est le gabarit — rien à synchroniser"
BACKUP_ROOT = ".sync-template"                       # sauvegardes de --apply (gitignoré)
RETIRES_DIR = "retires"                              # sous la sauvegarde : GABARIT_ONLY retirés de l'app

MAKEFILE, COMPOSE = "Makefile", "docker-compose.yml"
APP_MK, OVERRIDE = "app.mk", "docker-compose.override.yml"
HUB_APP = "hub-app.yaml"
ENV_EXAMPLE, ENV_FILE = ".env.example", ".env"
ENV_PIN_KEY = "APP_TEMPLATE_VERSION"
PACKAGE_JSON, LOCK_PATH = "frontend/package.json", "frontend/package-lock.json"
SOCLE_PACKAGE = "socle/frontend/package.json"        # @poulidor/hub-socle : file:../socle/frontend

# Classes du manifeste (spec §6.1) ; GABARIT_ONLY n'est jamais livré à une app.
COPY, MERGE, GENERATED_SYNC, GENERATED_ONCE, SKELETON, GABARIT_ONLY = (
    "COPY", "MERGE", "GENERATED_SYNC", "GENERATED_ONCE", "SKELETON", "GABARIT_ONLY")

# Toujours à l'app, quoi qu'en dise le manifeste — même avec --accept-all (contrainte parc,
# Review Focus 2). `hub-app.yaml` ne reçoit que ses clés nouvelles, `template-manifest.yaml`
# n'est réécrit que par l'avance du pin : tous deux passent par leur voie dédiée.
NEVER_TOUCH = frozenset({
    APP_MK, OVERRIDE, ENV_FILE, "VERSION", "CHANGELOG.md", "README.md", "LICENSE.md",
    "depends.yaml", "backend/apt-packages.txt", "backend/requirements-app.txt", HUB_APP, MANIFEST_NAME})
# Chemins gérés par un autre outil (spec §6.7) : listés avec la commande qui montre leur état.
MANAGED_CHECK = {"sync-app-skills.sh": "make sync-skills-check", "update_design_system.py": "make update-ds"}

# État d'un fichier COPY de l'app face au gabarit.
ABSENT, IDENTIQUE, BASE, DIFFERENT = "absent", "identique", "base", "different"


class GabaritIntrouvable(Exception):
    """Ni `HUBTEMPLATE_DIR` ni la remontée depuis l'app ne désignent le gabarit."""


class CheckoutIncoherent(Exception):
    """Le checkout du gabarit ne peut servir de base à une app épinglée : antérieur au pin,
    ou qui ne connaît pas ce pin (rien n'est écrit, exit 2)."""


class ManifesteInvalide(ValueError):
    """Un chemin du manifeste n'est pas un chemin relatif propre à l'app (`..`, absolu, vide) :
    écart nommé, rien n'est écrit."""

    def __init__(self, offenders: list[str]):
        super().__init__("manifeste invalide — " + " ; ".join(offenders))
        self.offenders = offenders


class EcritureRefusee(OSError):
    """Rien n'est écrit : le fichier, ou l'un de ses parents, est un lien symbolique."""


RAISON_LIEN = "lien symbolique : rien écrit (le fichier, ou l'un de ses dossiers parents, est un lien)"
RAISON_HORS_APP = "chemin résolu hors de l'app : rien écrit"


# ---------------------------------------------------------------------------
# Git : lecture seule dans le dépôt du gabarit
# ---------------------------------------------------------------------------

def _git(root: Path, *args: str, stdin: bytes | None = None) -> bytes | None:
    """Sortie d'une commande git lancée dans `root` ; None si elle échoue (pas un
    dépôt, chemin absent du commit…). Ici l'échec git est un « introuvable », pas
    une faute : il se traduit par l'absence de base, jamais par une exception."""
    proc = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True)
    return proc.stdout if proc.returncode == 0 else None


# ---------------------------------------------------------------------------
# Trouver le gabarit, lire le manifeste
# ---------------------------------------------------------------------------

def _has_gabarit_markers(directory: Path) -> bool:
    return (directory / MANIFEST_NAME).is_file() and (directory / VERSION_FILE).is_file()


def _is_gabarit(directory: Path) -> bool:
    """Détecté par remontée : le nom `HUBapp_TEMPLATE_base` fait partie du contrat."""
    return directory.name == GABARIT_DIRNAME and _has_gabarit_markers(directory)


def is_gabarit_root(app_root: Path) -> bool:
    """`app_root` est le gabarit lui-même : `scripts/build_manifest.py` à sa racine
    (GABARIT_ONLY, jamais livré à une app). Rien à synchroniser, jamais rien d'écrit."""
    return (Path(app_root) / GABARIT_MARKER).is_file()


def find_gabarit(app_root: Path, env: Mapping[str, str] = os.environ) -> Path:
    """Dossier du gabarit.

    `HUBTEMPLATE_DIR` s'il est renseigné — vide ou blanc compte pour absent : `make`
    exporte la variable même quand son wildcard ne résout pas, et `Path("")` est la
    racine de l'app. Tout dossier portant `template-manifest.yaml` et `VERSION` est
    accepté, quel que soit son nom (un checkout renommé du gabarit reste utilisable) ;
    l'exigence de nom vaut pour la détection par remontée seulement. Jamais `app_root`
    lui-même : une app porte sa propre copie du manifeste et son VERSION, elle n'est pas
    son gabarit (la prendre pour tel la déclarerait « à niveau »). Sinon le premier
    dossier `HUBapp_TEMPLATE_base` (manifeste et VERSION) rencontré en remontant depuis
    le parent d'`app_root`. Lève `GabaritIntrouvable` sinon."""
    explicit = (env.get(ENV_GABARIT_DIR) or "").strip()
    if explicit:
        candidate = Path(explicit)
        if not _has_gabarit_markers(candidate):
            raise GabaritIntrouvable(
                f"{ENV_GABARIT_DIR}={explicit} n'est pas le gabarit : attendu un dossier "
                f"contenant {MANIFEST_NAME} et {VERSION_FILE}")
        if candidate.resolve() == Path(app_root).resolve():
            raise GabaritIntrouvable(
                f"{ENV_GABARIT_DIR}={explicit} désigne l'app elle-même ({MANIFEST_NAME} et "
                f"{VERSION_FILE} sont SA copie du manifeste et SON numéro de version) — "
                f"indiquez le dossier du gabarit, ou laissez la variable vide pour la remontée")
        return candidate
    root = Path(app_root).resolve()
    for parent in list(root.parents)[:WALK_UP_PARENTS]:
        candidate = parent / GABARIT_DIRNAME
        if _is_gabarit(candidate):
            return candidate
    raise GabaritIntrouvable(
        f"gabarit introuvable depuis {root} : aucun dossier {GABARIT_DIRNAME}/ (avec "
        f"{MANIFEST_NAME} et {VERSION_FILE}) dans les {WALK_UP_PARENTS} niveaux au-dessus, "
        f"et {ENV_GABARIT_DIR} non renseigné — exportez {ENV_GABARIT_DIR}=<chemin du gabarit>")


def read_version(root: Path) -> str:
    """Contenu de `VERSION` (strip)."""
    return (root / VERSION_FILE).read_text(encoding="utf-8").strip()


def _read_manifest(path: Path) -> dict:
    if yaml is None:
        raise SystemExit("✗ PyYAML est requis (pip install pyyaml)")
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{path} : un mapping est attendu au premier niveau")
    return doc


def _why_invalid_path(rel: object) -> str | None:
    """Pourquoi un chemin de manifeste est refusé : vide, absolu, `..` (ou `.`), composante
    vide, barre oblique inverse — tout chemin qui ne désigne pas, proprement, un fichier de
    l'app. None s'il est valide."""
    if not isinstance(rel, str) or not rel.strip():
        return "chemin vide"
    if rel != rel.strip() or "\\" in rel or "\x00" in rel:
        return "chemin mal formé"
    if os.path.isabs(rel) or rel.startswith("~") or re.match(r"^[A-Za-z]:", rel):
        return "chemin absolu"
    if any(part in ("", ".", "..") for part in rel.split("/")):
        return "chemin qui remonte ou composante vide (`..`, `.`, `//`)"
    return None


def load_manifest(app_root: Path, gabarit: Path) -> dict:
    """Manifeste qui décrit ce que l'app a reçu : celui qu'elle porte (R2+), sinon
    celui du gabarit (app antérieure : adoption, aucun pin).

    Clés du YAML (`files`, `generated_only`, `merge`, `version` — celle du fichier
    lu), `files`/`generated_only`/`merge` ramenés à liste/dict s'ils manquent, plus
    `pin` : version épinglée par l'app, None en adoption (le manifeste du gabarit
    déclare sa version courante, il n'épingle rien — voir `has_pin`). Chaque chemin de
    `files`, `generated_only` et `merge` est validé (`_why_invalid_path`) : un chemin qui
    sortirait de l'app lève `ManifesteInvalide` — rien n'est écrit."""
    app_copy = app_root / MANIFEST_NAME
    adoption = not app_copy.is_file()
    doc = _read_manifest(gabarit / MANIFEST_NAME if adoption else app_copy)
    manifest = dict(doc)
    manifest["files"] = doc.get("files") or []
    manifest["generated_only"] = doc.get("generated_only") or []
    manifest["merge"] = doc.get("merge") or {}
    manifest["pin"] = None if adoption else (doc.get("version") or None)
    offenders = []
    for section, paths in (("files", [entry.get("path") for entry in manifest["files"] if isinstance(entry, dict)]),
                           ("generated_only", manifest["generated_only"]),
                           ("merge", list(manifest["merge"]) if isinstance(manifest["merge"], dict) else [])):
        for path in paths:
            why = _why_invalid_path(path)
            if why:
                offenders.append(f"{section} : {path!r} ({why})")
    if offenders:
        raise ManifesteInvalide(offenders)
    return manifest


def has_pin(manifest: dict) -> bool:
    """L'app épingle une version du gabarit ; False en adoption (manifeste du gabarit)."""
    return isinstance(manifest.get("pin"), str) and bool(manifest["pin"].strip())


def _semver(version: str) -> tuple[int, int, int] | None:
    """`(majeur, mineur, correctif)` d'un numéro `X.Y.Z` ; None s'il n'est pas semver."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", (version or "").strip())
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def checkout_incoherent(manifest: dict, gabarit: Path) -> str | None:
    """Pourquoi le checkout du gabarit ne peut servir une app épinglée (rien n'est écrit,
    exit 2) : son `VERSION` est antérieur au pin — un `--apply` écraserait l'app avec
    l'ancienne version et reculerait le pin —, ou le pin est absent de son historique
    (checkout incomplet, autre branche, VERSION non commitée : aucune base de fusion
    fiable). None sans pin (adoption), pour un checkout cohérent, et quand le pin EST le
    numéro du checkout (la base est alors le checkout présent : une app générée depuis un
    gabarit dont le bump n'est pas encore commité reste synchronisable). Hors dépôt git
    (gabarit exporté), il n'y a pas d'historique : seul le numéro de version est
    comparable, la base vient alors du sha256 de la copie du manifeste."""
    if not has_pin(manifest):
        return None
    pin, local = manifest["pin"], read_version(gabarit)
    pin_version, local_version = _semver(pin), _semver(local)
    if pin_version and local_version and pin_version > local_version:
        return (f"checkout du gabarit antérieur au pin ({pin}) : le checkout porte {local} — "
                f"mettez à jour HUBapp_TEMPLATE_base")
    if pin.strip() == local.strip():
        return None                                   # la base est le checkout présent (VERSION non commitée compris)
    if _git(gabarit, "rev-parse", "--verify", "HEAD") is None:
        return None
    if gabarit_commit_for_version(gabarit, pin) is None:
        return (f"pin {pin} introuvable dans l'historique du gabarit (checkout incomplet, "
                f"autre branche, VERSION non commitée ?) — mettez à jour HUBapp_TEMPLATE_base")
    return None


# ---------------------------------------------------------------------------
# Qualifier un fichier
# ---------------------------------------------------------------------------

def sha256_of(path: Path) -> str | None:
    """Sha256 du fichier ; None s'il est absent (ou illisible)."""
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 16), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def file_state(app_root: Path, gabarit: Path, entry: dict) -> str:
    """État d'un fichier COPY : `absent` de l'app, `identique` au gabarit courant,
    `base` (l'app porte la version du gabarit qu'elle épinglait : `entry["sha256"]`),
    sinon `different`."""
    app_sum = sha256_of(app_root / entry["path"])
    if app_sum is None:
        return ABSENT
    if app_sum == sha256_of(gabarit / entry["path"]):
        return IDENTIQUE
    if app_sum == entry.get("sha256"):
        return BASE
    return DIFFERENT


# ---------------------------------------------------------------------------
# Résolution de la base : version du gabarit → commit ; contenu → commit
# ---------------------------------------------------------------------------

def gabarit_commit_for_version(gabarit: Path, version: str) -> str | None:
    """Commit du gabarit portant `version` : tag `v<version>` s'il existe, sinon
    premier commit en remontant `git log -- VERSION` dont `VERSION` vaut `version`
    (le gabarit du parc n'a pas de tags) ; None si introuvable."""
    tag = _git(gabarit, "rev-parse", "-q", "--verify", f"refs/tags/v{version}^{{commit}}")
    if tag:
        return tag.decode().strip()
    log = _git(gabarit, "log", "--format=%H", "--", VERSION_FILE)
    for commit in (log or b"").split():
        shown = _git(gabarit, "show", f"{commit.decode()}:{VERSION_FILE}")
        if shown is not None and shown.decode("utf-8", errors="replace").strip() == version:
            return commit.decode()
    return None


def find_base_commit_by_content(gabarit: Path, rel_path: str, content: bytes) -> str | None:
    """Premier commit du gabarit où `rel_path` est byte-identique à `content` : l'historique
    est interrogé par l'identité du blob (`git log --all --find-object`). Lecture stricte du
    dépôt du gabarit — sous `--check` comme sous `--apply` : l'identifiant se calcule sans
    écrire (`git hash-object --stdin`, jamais `-w`), et un contenu jamais commité n'a pas de
    blob dans le dépôt — `git cat-file -e` le dit, on s'arrête là. None si ce contenu n'a
    jamais été celui du gabarit (ou hors dépôt git : gabarit exporté)."""
    blob = _git(gabarit, "hash-object", "--stdin", stdin=content)
    if blob is None:
        return None
    blob = blob.strip().decode()
    if _git(gabarit, "cat-file", "-e", f"{blob}^{{blob}}") is None:
        return None
    log = _git(gabarit, "log", "--all", "--format=%H", f"--find-object={blob}")
    for commit in (log or b"").split():
        if _git(gabarit, "show", f"{commit.decode()}:{rel_path}") == content:
            return commit.decode()
    return None


# ---------------------------------------------------------------------------
# Ce que le gabarit livre, ce que l'app a reçu : les fichiers à comparer
# ---------------------------------------------------------------------------

def _gabarit_manifest(gabarit: Path) -> dict:
    """Manifeste courant du gabarit : `files`, `merge`, `version` ramenés à liste/dict."""
    doc = _read_manifest(Path(gabarit) / MANIFEST_NAME)
    return {"version": doc.get("version"), "files": doc.get("files") or [], "merge": doc.get("merge") or {}}


def deliverables(manifest: dict, gabarit: Path) -> list[dict]:
    """Fichiers à comparer, chacun vu une seule fois : ceux que le gabarit livre (son
    manifeste courant : classe, `managed_by`, `overridable` — un fichier livré depuis le
    pin ne figure pas encore dans la copie de l'app) et ceux que l'app a reçus (sa copie).
    Pour un COPY, `sha256` est la base reçue par l'app quand sa copie la connaît — c'est
    elle qui dit d'où vient le fichier —, sinon celle du gabarit courant."""
    entries: dict[str, dict] = {}
    for entry in manifest.get("files") or []:
        if entry.get("path"):
            entries[entry["path"]] = dict(entry)
    for entry in _gabarit_manifest(gabarit)["files"]:
        if not entry.get("path"):
            continue
        received = entries.get(entry["path"], {})
        entries[entry["path"]] = {**received, **entry, "sha256": received.get("sha256") or entry.get("sha256")}
    return list(entries.values())


def merge_rules(manifest: dict, gabarit: Path) -> dict:
    """Stratégies de fusion par chemin : celles du gabarit courant, complétées par la
    copie de l'app (un chemin que le gabarit ne livre plus y garde sa règle)."""
    return {**(manifest.get("merge") or {}), **_gabarit_manifest(gabarit)["merge"]}


def _read_bytes(path: Path) -> bytes | None:
    """Octets du fichier ; None s'il est absent (ou illisible)."""
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def copy_state(app_root: Path, gabarit: Path, entry: dict, base_commit: str | None = None,
               app_bytes: bytes | None = None) -> tuple[str, bytes | None]:
    """(état, base) d'un fichier COPY — les états de `file_state`, la base en plus.
    `app_bytes` : contenu à considérer pour le fichier de l'app (celui du disque par défaut :
    l'extracteur simule ainsi le résultat d'une extraction sans rien écrire).

    La base est la version du gabarit dont procède le fichier de l'app, lue dans
    l'historique (rien n'est écrit) : la version épinglée (`base_commit`, `git show`), sans
    quoi — app sans pin, version inconnue de l'historique — une version antérieure
    retrouvée par contenu ; hors dépôt git, le sha256 de la copie du manifeste fait foi.
    `base` : l'app porte exactement une version du gabarit, sans y avoir touché. Un contenu
    modifié dont aucune version ne correspond garde la version épinglée pour base de la
    fusion 3 voies (`different`, base non nulle) ; sans aucune (`different`, base None),
    `--apply` refuse. Un contenu que la copie du manifeste présente comme la base alors
    que le gabarit ne l'a jamais porté est une modification de l'app : jamais écrasé."""
    rel = entry["path"]
    if app_bytes is None:
        app_bytes = _read_bytes(Path(app_root) / rel)
    if app_bytes is None:
        return ABSENT, None
    if app_bytes == _read_bytes(Path(gabarit) / rel):
        return IDENTIQUE, app_bytes
    pinned = _git(gabarit, "show", f"{base_commit}:{rel}") if base_commit else None
    if pinned is not None:
        if pinned == app_bytes:
            return BASE, pinned
    elif entry.get("sha256") == hashlib.sha256(app_bytes).hexdigest():
        return BASE, app_bytes
    if find_base_commit_by_content(gabarit, rel, app_bytes):
        return BASE, app_bytes                      # version plus ancienne que le pin : copie pure
    return DIFFERENT, pinned


# ---------------------------------------------------------------------------
# GENERATED_SYNC : le lockfile (régénéré par npm, jamais copié ni fusionné)
# ---------------------------------------------------------------------------

SANS_FRONTEND, A_JOUR, A_REGENERER = "sans_frontend", "a_jour", "a_regenerer"
DEJA_A_JOUR, REGENERE, IMPOSSIBLE = "deja_a_jour", "regenere", "impossible"


def lock_state(app_root: Path) -> str:
    """`frontend/package-lock.json` face à `frontend/package.json` : `sans_frontend` (pas de
    package.json dans l'app : rien à régénérer), `a_jour`, ou `a_regenerer` — lockfile absent
    ou illisible, ou `packages[""].version` différente de la version de `package.json`."""
    root = Path(app_root)
    try:
        wanted = json.loads((root / PACKAGE_JSON).read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return SANS_FRONTEND
    try:
        got = json.loads((root / LOCK_PATH).read_text(encoding="utf-8"))["packages"][""]["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return A_REGENERER
    return A_JOUR if got == wanted else A_REGENERER


def _npm_install(frontend: Path) -> int:
    """`npm install --silent` dans `frontend/` ; le code de npm (0 = succès). En échec, le
    stderr de npm est reproduit tel quel. Les tests le remplacent."""
    try:
        proc = subprocess.run(["npm", "install", "--silent", "--no-audit", "--no-fund"],
                              cwd=str(frontend), capture_output=True, text=True)
    except OSError as exc:                                   # npm absent du PATH
        print(f"npm introuvable ({exc.strerror or exc}) — installez Node (nvm) puis relancez", file=sys.stderr)
        return 127
    if proc.returncode != 0 and proc.stderr.strip():
        print(proc.stderr.strip()[-2000:], file=sys.stderr)
    return proc.returncode


def lock_message(app_root: Path, status: str) -> str:
    """Message qui accompagne l'issue du lockfile."""
    if status == IMPOSSIBLE:
        if not (Path(app_root) / SOCLE_PACKAGE).is_file():
            return (f"{SOCLE_PACKAGE} absent de l'app : lien socle manquant — "
                    f"ln -s ../../HUBsocle socle puis relancer (le lockfile référence "
                    f"@poulidor/hub-socle par file:../socle/frontend)")
        return f"npm install a échoué dans frontend/ (sortie de npm ci-dessus) — corriger puis relancer"
    if status == REGENERE:
        return f"npm install a régénéré {LOCK_PATH}"
    return f"{LOCK_PATH} est à jour de frontend/package.json"


def regenerate_lock(app_root: Path, force: bool = False) -> str:
    """Régénère `frontend/package-lock.json` (GENERATED_SYNC) par `npm install --silent` dans
    `frontend/` : `deja_a_jour` (le lockfile porte la version de `package.json` — rien n'est
    lancé, sauf `force` : `package.json` vient d'être fusionné), `regenere`, ou `impossible` —
    `socle/frontend/package.json` absent de l'app (lien `socle` manquant : « ln -s ../../HUBsocle
    socle puis relancer »), ou npm en échec. Le message est rendu par `lock_message`."""
    root = Path(app_root)
    if not force and lock_state(root) == A_JOUR:
        return DEJA_A_JOUR
    if not (root / SOCLE_PACKAGE).is_file():
        return IMPOSSIBLE
    return REGENERE if _npm_install(root / "frontend") == 0 else IMPOSSIBLE


# ---------------------------------------------------------------------------
# Fusions des fichiers que l'app enrichit (MERGE) : lines, keys, env_keys
# ---------------------------------------------------------------------------

# Issue d'une fusion à l'écriture ; `merge_result` (simulation, lecture seule) la rend
# propre / a_fusionner / conflit.
DEJA_FUSIONNE, FUSIONNE, CONFLIT = "deja_fusionne", "fusionne", "conflit"
PROPRE, A_FUSIONNER = "propre", "a_fusionner"
_SIMULATED = {DEJA_FUSIONNE: PROPRE, FUSIONNE: A_FUSIONNER, CONFLIT: CONFLIT}
# Issue de l'application d'une copie pure (`apply_copy`).
CREE, ECRASE, REFUSE, ACCEPTE = "cree", "ecrase", "refuse", "accepte"
STRATEGIES = ("lines", "keys", "env_keys")
_RE_ENV_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")
_RE_TOP_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):")
_RE_PIN = re.compile(rf"^{ENV_PIN_KEY}=.*$", re.MULTILINE)

# Rappels de fin de `--apply` (docs/SYNC_TEMPLATE.md §3) ; `npm run build` s'y ajoute quand
# le lockfile a été régénéré.
RAPPELS = ("make update-env", "python3 scripts/bump_version.py --check", "make lint", "make sync-env")
RAPPEL_LOCK = "npm run build"


def _split_lines(text: str) -> tuple[list[str], bool]:
    """Lignes sans leur fin de ligne + présence d'un retour final."""
    if not text:
        return [], False
    lines = text.split("\n")
    trailing = lines[-1] == ""
    return (lines[:-1] if trailing else lines), trailing


def _merge_lines(app_text: str, gab_text: str) -> tuple[str, str | None]:
    """Union : toute ligne du gabarit absente de l'app entre à sa place d'après le
    gabarit — juste après la ligne gabarit qui la précède (déjà dans l'app ou venant
    d'y entrer), sinon avant la première ligne commune qui la suit, sinon en fin de
    fichier. Les lignes de l'app sont conservées ; jamais de conflit."""
    app_lines, app_trailing = _split_lines(app_text)
    gab_lines, gab_trailing = _split_lines(gab_text)
    present = set(app_lines)
    result = list(app_lines)
    anchor = -1                      # index dans `result` de la dernière ligne du gabarit placée
    changed = False
    for index, line in enumerate(gab_lines):
        if line in present:
            positions = [i for i, candidate in enumerate(result) if candidate == line]
            after = [i for i in positions if i > anchor]
            anchor = after[0] if after else max(anchor, positions[0])
            continue
        if anchor >= 0:
            position = anchor + 1
        else:
            following = next((candidate for candidate in gab_lines[index + 1:] if candidate in present), None)
            position = result.index(following) if following is not None else len(result)
        result.insert(position, line)
        present.add(line)
        anchor = position
        changed = True
    if not changed:
        return DEJA_FUSIONNE, None
    return FUSIONNE, "\n".join(result) + ("\n" if (app_trailing or gab_trailing) and result else "")


def _merge_keys(app_text: str, gab_text: str, rules: dict, base_text: str | None) -> tuple[str, str | None, list[str]]:
    """Pour chaque clé listée (`rules` : toute clé autre que `strategy`, ex. `scripts`,
    `devDependencies`), la valeur du gabarit remplace celle de l'app si différente ;
    tout le reste du fichier (nom, version, dépendances, scripts métier) est à l'app.
    Conflit — rien d'écrit, la clé est nommée — si l'app a redéfini une clé ET que le
    gabarit l'a changée depuis le pin (`base_text` = contenu du gabarit au commit du
    pin ; sans base, la valeur du gabarit l'emporte). Sans le fichier d'un côté comme
    de l'autre — app sans frontend, chemin MERGE que le gabarit ne livre plus — :
    rien à fusionner, rien n'est créé. JSON invalide ou section qui n'est pas un
    objet : exception, rien n'est écrit."""
    if not app_text or not gab_text:
        return DEJA_FUSIONNE, None, []
    app, gab = json.loads(app_text), json.loads(gab_text)
    base = json.loads(base_text) if base_text is not None else {}
    changed, conflits = False, []
    for section, keys in rules.items():
        gab_section = gab.get(section)
        if section == "strategy" or not isinstance(keys, list) or not isinstance(gab_section, dict):
            continue                     # pas une section de clés, ou que le gabarit ne livre plus
        app_section = app.setdefault(section, {})
        base_section = base.get(section) if isinstance(base.get(section), dict) else {}
        for key in keys:
            if key not in gab_section or app_section.get(key) == gab_section[key]:
                continue                 # clé retirée du gabarit, ou déjà à niveau
            if key in base_section:
                redefined_by_app = app_section.get(key) != base_section[key]
                changed_by_gabarit = base_section[key] != gab_section[key]
                if redefined_by_app and changed_by_gabarit:
                    conflits.append(f"{section}.{key}")
                    continue
                if redefined_by_app:     # le gabarit ne l'a pas touchée : la valeur de l'app est la sienne
                    continue
            app_section[key] = gab_section[key]
            changed = True
    if conflits:
        return CONFLIT, None, conflits
    if not changed:
        return DEJA_FUSIONNE, None, []
    return FUSIONNE, json.dumps(app, indent=2, ensure_ascii=False) + "\n", []


def _merge_env_keys(app_text: str, gab_text: str) -> tuple[str, str | None]:
    """Les clés (`NOM=`) du gabarit absentes de l'app sont ajoutées, avec les lignes de
    commentaire de leur paragraphe (depuis la dernière ligne vide) qui manquent à
    l'app — une fois chacune. Aucune valeur existante n'est changée. Le pin
    `APP_TEMPLATE_VERSION` n'est JAMAIS ajouté ici : il ne vient que de l'avance du
    pin (qui n'a lieu que lorsque plus rien n'est à trancher)."""
    app_lines, _ = _split_lines(app_text)
    gab_lines, _ = _split_lines(gab_text)
    app_set = set(app_lines)
    present = {match.group(1) for match in map(_RE_ENV_KEY.match, app_lines) if match}
    out = list(app_lines)
    for index, line in enumerate(gab_lines):
        match = _RE_ENV_KEY.match(line)
        if not match or match.group(1) in present or match.group(1) == ENV_PIN_KEY:
            continue
        paragraph = index
        while paragraph > 0 and gab_lines[paragraph - 1].strip():
            paragraph -= 1
        block = [candidate for candidate in gab_lines[paragraph:index]
                 if candidate.startswith("#") and candidate not in app_set]
        if block and out and out[-1].strip():
            out.append("")
        out.extend(block)
        app_set.update(block)
        out.append(line)
        present.add(match.group(1))
    if out == app_lines:
        return DEJA_FUSIONNE, None
    return FUSIONNE, "\n".join(out) + "\n"


def _base_text(gabarit: Path, rel: str, commit: str | None) -> str | None:
    """Contenu de `rel` dans le gabarit au commit du pin ; None sans base."""
    shown = _git(gabarit, "show", f"{commit}:{rel}") if commit else None
    return shown.decode("utf-8") if shown is not None else None


def _pin_commit(app_root: Path, gabarit: Path) -> str | None:
    """Commit du gabarit correspondant au pin de l'app ; None sans pin (adoption)."""
    manifest = load_manifest(app_root, gabarit)
    return gabarit_commit_for_version(gabarit, manifest["pin"]) if has_pin(manifest) else None


def _plan_merge(app_root: Path, gabarit: Path, rel: str, rules: dict, base_commit: str | None = None
                ) -> tuple[str, str | None, list[str]]:
    """(issue, nouveau texte — None si rien à écrire, clés en conflit). Lecture seule."""
    strategy = (rules or {}).get("strategy")
    if strategy not in STRATEGIES:
        raise ValueError(f"stratégie de fusion inconnue {strategy!r} pour {rel} — "
                         f"attendue parmi {', '.join(STRATEGIES)}")
    app_path, gab_path = app_root / rel, gabarit / rel
    app_text = app_path.read_text(encoding="utf-8") if app_path.is_file() else ""
    gab_text = gab_path.read_text(encoding="utf-8") if gab_path.is_file() else ""
    if strategy == "lines":
        issue, new_text = _merge_lines(app_text, gab_text)
        return issue, new_text, []
    if strategy == "env_keys":
        issue, new_text = _merge_env_keys(app_text, gab_text)
        return issue, new_text, []
    base = _base_text(gabarit, rel, base_commit or _pin_commit(app_root, gabarit))
    return _merge_keys(app_text, gab_text, rules, base)


def _as_bytes(content: bytes | str) -> bytes:
    return content.encode("utf-8") if isinstance(content, str) else content


# Fichiers de l'app écrits (ou retirés) par le `--apply` en cours — posé par la primitive
# d'écriture `_write_file`, remis à zéro par `apply_all` : le bilan « quelque chose a
# changé » s'appuie sur ce qui a réellement été écrit, jamais sur une liste d'issues qui
# pourrait oublier l'extracteur (I3).
_written: set[Path] = set()


def _escape_reason(app_root: Path, rel: str) -> str | None:
    """Pourquoi rien ne sera écrit à `app_root/rel` : le fichier, ou l'un de ses dossiers
    parents jusqu'à la racine de l'app, est un lien symbolique (une écriture le suivrait et
    modifierait — ou créerait — la cible, hors de l'app), ou sa résolution sort de l'app.
    None si le chemin est sûr."""
    root = Path(app_root).resolve()
    path = root / rel
    current = path
    while True:
        if current.is_symlink():
            return RAISON_LIEN
        if current == root:
            break
        current = current.parent
    if not path.resolve().is_relative_to(root):
        return RAISON_HORS_APP
    return None


def _write_file(app_path: Path, content: bytes | str, mode_from: Path | None = None) -> None:
    """Écrit le fichier (octets ou texte) — LA primitive d'écriture de l'app. Un fichier, ou
    un de ses parents, lien symbolique : rien n'est écrit, `EcritureRefusee` (dernier
    rempart — les planificateurs refusent avant, en nommant le chemin). Un contenu déjà
    identique sur le disque n'est pas réécrit. `mode_from` : un fichier créé prend le mode
    de celui du gabarit (scripts exécutables)."""
    app_path = Path(app_path)
    data = _as_bytes(content)
    if app_path.is_symlink() or any(parent.is_symlink() for parent in app_path.parents):
        raise EcritureRefusee(f"{app_path} : {RAISON_LIEN}")
    if _read_bytes(app_path) == data:
        return
    app_path.parent.mkdir(parents=True, exist_ok=True)
    app_path.write_bytes(data)
    if mode_from is not None:
        app_path.chmod(stat.S_IMODE(mode_from.stat().st_mode))
    _written.add(app_path)


def _save_original(app_path: Path, backup_dir: Path, rel: str) -> Path:
    """Copie l'ancien fichier sous `backup_dir/<rel>` — une seule fois par run : quand un
    fichier est écrit deux fois (extraction puis écrasement, fusion puis pin), la copie
    sauvegardée reste l'originale."""
    saved = backup_dir / rel
    saved.parent.mkdir(parents=True, exist_ok=True)
    if not saved.exists():
        shutil.copy2(app_path, saved)
    return saved


def _write_diff(saved: Path, new_content: bytes | str, rel: str) -> None:
    """Diff unifié de la copie originelle (`a/<rel>`) au résultat (`b/<rel>`), à côté d'elle."""
    old_lines = saved.read_bytes().decode("utf-8", errors="replace").splitlines(keepends=True)
    new_lines = _as_bytes(new_content).decode("utf-8", errors="replace").splitlines(keepends=True)
    saved.with_name(saved.name + ".diff").write_text("".join(difflib.unified_diff(
        old_lines, new_lines, fromfile=f"a/{rel}", tofile=f"b/{rel}")), encoding="utf-8")


def _backup_and_write(app_path: Path, backup_dir: Path, rel: str, new_text: str | bytes) -> None:
    """Écrit `new_text` dans l'app après sauvegarde de l'ancien fichier (copie + diff unifié,
    toujours calculé depuis la copie originelle) sous `backup_dir/<rel>` et
    `backup_dir/<rel>.diff`. Rien n'est sauvegardé pour un fichier créé."""
    if app_path.is_file():
        _write_diff(_save_original(app_path, backup_dir, rel), new_text, rel)
    _write_file(app_path, new_text)


def merge_result(app_root: Path, gabarit: Path, rel: str, rules: dict, base_commit: str | None = None) -> str:
    """Fusion simulée, en mémoire : `propre`, `a_fusionner` ou `conflit` (`--check`)."""
    return _SIMULATED[_plan_merge(app_root, gabarit, rel, rules, base_commit)[0]]


def apply_merge(app_root: Path, gabarit: Path, rel: str, rules: dict, backup_dir: Path,
                base_commit: str | None = None) -> str:
    """Applique la fusion (`rules["strategy"]`) au fichier `rel` de l'app :
    `deja_fusionne` (rien à faire, rien d'écrit), `fusionne` (écrit, l'ancien fichier
    est sauvegardé sous `backup_dir`), `conflit` (rien d'écrit, les clés sont nommées
    sur stderr). `base_commit` : commit du gabarit du pin — absent, il est résolu
    depuis le manifeste de l'app."""
    issue, new_text, conflits = _plan_merge(app_root, gabarit, rel, rules, base_commit)
    if issue == CONFLIT:
        print(f"⚠ {rel} : conflit sur {', '.join(conflits)} — l'app et le gabarit ont "
              f"modifié cette clé depuis le pin", file=sys.stderr)
    elif new_text is not None:
        _backup_and_write(app_root / rel, backup_dir, rel, new_text)
    return issue


def apply_new_keys(app_root: Path, gabarit: Path, rel: str, backup_dir: Path) -> list[str]:
    """Clés de premier niveau du gabarit absentes de l'app (`hub-app.yaml`,
    GENERATED_ONCE) : ajoutées à la suite du fichier, bloc texte du gabarit tel quel
    (commentaires d'introduction compris) — rien de l'existant ne bouge. Retourne les
    clés ajoutées ; [] : rien à faire, rien n'est écrit."""
    app_path, gab_path = app_root / rel, gabarit / rel
    app_doc, gab_doc = (yaml.safe_load(path.read_text(encoding="utf-8")) for path in (app_path, gab_path))
    missing = [key for key in gab_doc if key not in app_doc]
    if not missing:
        return []
    gab_lines = gab_path.read_text(encoding="utf-8").split("\n")
    starts = [index for index, line in enumerate(gab_lines) if _RE_TOP_KEY.match(line)]
    blocks = {}
    for rank, start in enumerate(starts):
        top = start
        while top > 0 and gab_lines[top - 1].startswith("#"):
            top -= 1
        end = starts[rank + 1] if rank + 1 < len(starts) else len(gab_lines)
        blocks[_RE_TOP_KEY.match(gab_lines[start]).group(1)] = gab_lines[top:end]
    text = app_path.read_text(encoding="utf-8")
    for key in missing:
        if text and not text.endswith("\n\n"):
            text += "\n"
        text += "\n".join(blocks[key]).rstrip("\n") + "\n"
    _backup_and_write(app_path, backup_dir, rel, text)
    return missing


def new_hub_app_keys(app_root: Path, gabarit: Path) -> list[str]:
    """Clés de premier niveau du `hub-app.yaml` du gabarit absentes de celui de l'app
    (lecture seule) ; [] si l'un des deux manque ou est illisible."""
    if yaml is None:
        return []
    try:
        app_doc = yaml.safe_load((Path(app_root) / HUB_APP).read_text(encoding="utf-8"))
        gab_doc = yaml.safe_load((Path(gabarit) / HUB_APP).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    if not isinstance(app_doc, dict) or not isinstance(gab_doc, dict):
        return []
    return [key for key in gab_doc if key not in app_doc]


# ---------------------------------------------------------------------------
# --check : le rapport (lecture seule), sortie humaine et JSON
# ---------------------------------------------------------------------------

@dataclass
class Report:
    """État de l'app face au gabarit, en lecture seule (`--check`).

    Les listes nomment les écarts : COPY `base` (porte une version passée du gabarit,
    écrasé), `different` (fusion 3 voies, conflit ou refus), `absent` (créé) ; conflits
    MERGE ; lockfile à régénérer. `a_niveau` : aucun écart actionnable. Information, jamais
    comptée : `managed` (chemin → outil, spec §6.7), `pin_en_retard`, et tout ce qui suit."""
    app: str
    pin: str | None
    gabarit_version: str
    copy_identique: int
    copy_base: list[str]
    copy_different: list[str]
    copy_absent: list[str]
    merge_conflits: list[str]
    merge_propres: int
    generated_sync_a_regenerer: bool
    managed: dict[str, str]
    a_niveau: bool
    pin_en_retard: bool
    # --- information, jamais comptée
    gabarit: str = ""
    copy_refuses: list[str] = field(default_factory=list)        # parmi `copy_different` : refusées par --apply sauf --accept
    copy_conflits: list[str] = field(default_factory=list)       # parmi `copy_different` : fusion 3 voies en conflit, rien d'écrit
    raisons: dict[str, str] = field(default_factory=dict)         # chemin → pourquoi il est refusé
    merge_a_fusionner: list[str] = field(default_factory=list)     # fusion propre, appliquée sans décision
    hub_app_cles_nouvelles: list[str] = field(default_factory=list)
    retires: list[str] = field(default_factory=list)               # plus livrés par le gabarit, conservés
    deplacements: dict[str, list[str]] = field(default_factory=dict)  # extracteur : fichier → spécificités déplacées
    cibles_retirees: list[str] = field(default_factory=list)       # extracteur : cibles que le gabarit a retirées (non déplacées)
    notes: list[str] = field(default_factory=list)
    est_gabarit: bool = False
    # --- écarts actionnables (comptés)
    gabarit_only_presents: list[str] = field(default_factory=list)  # GABARIT_ONLY présents dans l'app : retirés par --apply
    refus_ecriture: dict[str, str] = field(default_factory=dict)    # chemin → raison (lien symbolique) : rien d'écrit
    manifest_invalide: list[str] = field(default_factory=list)      # chemins refusés du manifeste : rien d'écrit

    def nb_ecarts(self) -> int:
        """Nombre d'écarts actionnables (ce qui met `a_niveau` à faux)."""
        return (len(self.copy_base) + len(self.copy_different) + len(self.copy_absent)
                + len(self.merge_conflits) + int(self.generated_sync_a_regenerer)
                + len(self.gabarit_only_presents) + len(self.refus_ecriture) + len(self.manifest_invalide))


def _empty_report(app_root: Path, **fields) -> Report:
    defaults = dict(app=Path(app_root).name, pin=None, gabarit_version="", copy_identique=0, copy_base=[],
                    copy_different=[], copy_absent=[], merge_conflits=[], merge_propres=0,
                    generated_sync_a_regenerer=False, managed={}, a_niveau=True, pin_en_retard=False)
    return Report(**{**defaults, **fields})


def build_report(app_root: Path, gabarit: Path | None = None, env: Mapping[str, str] = os.environ) -> Report:
    """Rapport de l'app face au gabarit — strictement en lecture seule, dans l'app comme dans
    le dépôt du gabarit. MERGE simulé en mémoire (`merge_result`) ; GENERATED_SYNC : le
    lockfile est à régénérer s'il manque ou si sa version diffère de `package.json` ;
    GENERATED_ONCE : seules les clés nouvelles de `hub-app.yaml` sont signalées ; SKELETON
    n'est jamais compté ; GABARIT_ONLY présent dans l'app (reliquat d'une génération
    ancienne) est un écart : `--apply` le retire ; les chemins `managed_by` sont listés,
    jamais comparés. Une copie `different` est qualifiée comme le fera `--apply` (fusion
    3 voies simulée sur des copies jetables : propre, conflit, ou déjà appliquée — ce qui
    reste est alors une spécificité à déplacer ou à `--accept`). Un chemin qui sort de
    l'app par un lien symbolique, ou un manifeste au chemin invalide : écart nommé, rien
    ne sera écrit. `gabarit` absent : `find_gabarit` (`HUBTEMPLATE_DIR`, sinon remontée).
    Lève `GabaritIntrouvable`, `CheckoutIncoherent`."""
    app_root = Path(app_root)
    if is_gabarit_root(app_root):
        return _empty_report(app_root, est_gabarit=True)
    gabarit = Path(gabarit) if gabarit is not None else find_gabarit(app_root, env)
    try:
        gabarit_version = read_version(gabarit)
    except OSError as exc:
        raise GabaritIntrouvable(f"{gabarit} : {VERSION_FILE} illisible ({exc.strerror or exc})") from exc
    try:
        manifest = load_manifest(app_root, gabarit)
    except ManifesteInvalide as exc:
        report = _empty_report(app_root, a_niveau=False, gabarit=str(gabarit), gabarit_version=gabarit_version)
        report.manifest_invalide = list(exc.offenders)
        report.notes.append(f"{MANIFEST_NAME} : manifeste invalide — rien n'est écrit par --apply")
        return report
    reason = checkout_incoherent(manifest, gabarit)
    if reason:
        raise CheckoutIncoherent(reason)
    entries = deliverables(manifest, gabarit)
    base_commit = gabarit_commit_for_version(gabarit, manifest["pin"]) if has_pin(manifest) else None
    rules = merge_rules(manifest, gabarit)
    report = _empty_report(app_root, pin=manifest["pin"], gabarit_version=gabarit_version, a_niveau=False,
                           gabarit=str(gabarit))
    for entry in entries:
        rel, cls = entry["path"], entry.get("class")
        if entry.get("managed_by"):
            report.managed[rel] = entry["managed_by"]
            continue
        writable = cls == GABARIT_ONLY or (not _protected(rel) and (
            (cls == COPY and rel != MANIFEST_NAME) or (cls == MERGE and rel in rules)
            or (cls == GENERATED_SYNC and rel == LOCK_PATH) or rel == HUB_APP))
        why = _escape_reason(app_root, rel) if writable else None
        if cls == GABARIT_ONLY:
            if not ((app_root / rel).exists() or (app_root / rel).is_symlink()):
                continue                                   # jamais livré, jamais présent : rien à dire
            if why:
                report.refus_ecriture[rel] = why
            else:
                report.gabarit_only_presents.append(rel)  # reliquat d'une génération ancienne : écart
            continue
        if cls == COPY and rel != MANIFEST_NAME:                 # la copie du manifeste EST le pin
            if _read_bytes(gabarit / rel) is None:
                report.retires.append(rel)
                continue
            if why:
                report.refus_ecriture[rel] = why
                continue
            state, base = copy_state(app_root, gabarit, entry, base_commit)
            app_bytes = None                               # ce que --apply verra du fichier (l'extracteur passe avant)
            if state == DIFFERENT and rel in EXTRACTED_FILES:
                pred = _predict_extraction(app_root, gabarit, entry, base_commit)
                if pred.retirees:
                    report.cibles_retirees.extend(pred.retirees)
                if pred.moves:
                    report.deplacements[rel] = pred.moves
                    base, state, app_bytes = pred.base, (DIFFERENT if pred.state in (DIFFERENT, IDENTIQUE) else pred.state), pred.remaining_bytes
            if state == IDENTIQUE:
                report.copy_identique += 1
            elif state == ABSENT:
                report.copy_absent.append(rel)
            elif state == BASE:
                report.copy_base.append(rel)
            else:
                report.copy_different.append(rel)
                issue, _, refusal = _plan_copy(app_root, gabarit, entry, base_commit, (), app_bytes=app_bytes)
                if issue == CONFLIT:
                    report.copy_conflits.append(rel)
                elif issue == REFUSE:
                    report.copy_refuses.append(rel)
                    report.raisons[rel] = refusal or _why_refused(base)
        elif cls == MERGE and rel in rules:
            if why:
                report.refus_ecriture[rel] = why
                continue
            try:
                result = merge_result(app_root, gabarit, rel, rules[rel], base_commit)
            except (ValueError, TypeError, AttributeError) as exc:  # JSON invalide, stratégie inconnue…
                report.merge_conflits.append(rel)
                report.notes.append(f"{rel} : fusion impossible — {exc}")
                continue
            if result == PROPRE:
                report.merge_propres += 1
            elif result == A_FUSIONNER:
                report.merge_a_fusionner.append(rel)
            else:
                report.merge_conflits.append(rel)
        elif cls == GENERATED_SYNC and rel == LOCK_PATH:
            if why:                                       # écrit par npm, hors primitive : jamais à travers un lien
                report.refus_ecriture[rel] = why
            else:
                report.generated_sync_a_regenerer = lock_state(app_root) == A_REGENERER
        elif cls == GENERATED_ONCE and rel == HUB_APP:
            if why:
                report.refus_ecriture[rel] = why
                continue
            report.hub_app_cles_nouvelles = new_hub_app_keys(app_root, gabarit)
    report.pin_en_retard = has_pin(manifest) and manifest["pin"] != gabarit_version
    report.gabarit_only_presents.sort()                # stable pour `--json` (hubctl)
    report.a_niveau = report.nb_ecarts() == 0
    return report


def _managed_lines(managed: dict[str, str]) -> list[str]:
    """Un bloc par outil : les chemins ramenés à leur dossier commun (`…/**`)."""
    by_tool: dict[str, list[str]] = {}
    for path, tool in managed.items():
        by_tool.setdefault(tool, []).append(path)
    lines = []
    for tool, paths in by_tool.items():
        if len(paths) == 1:
            scope = paths[0]
        else:
            try:
                scope = f"{os.path.commonpath(paths)}/**"
            except ValueError:
                scope = f"{len(paths)} chemins"
        check = MANAGED_CHECK.get(tool)
        lines.append(f"ℹ️ {scope} : géré par {tool}" + (f" : {check}" if check else "") + " (non compté)")
    return lines


def _moved_note(rel: str, moves: list[str]) -> str:
    """Ce que `--apply` déplacera pour `rel` (extracteur de spécificités)."""
    dest = APP_MK if rel == MAKEFILE else OVERRIDE
    return (f"{len(moves)} spécificité(s) propre(s) à l'app déplacée(s) vers {dest} : "
            f"{', '.join(moves)} (par --apply)")


def _retired_note(retirees: list[str]) -> str:
    """Rien quand aucune cible n'a été retirée par le gabarit (pas de liste vide affichée)."""
    if not retirees:
        return ""
    return f" ; cible(s) retirée(s) par le gabarit : {', '.join(retirees)} (non déplacée(s) : elles partent avec l'ancien Makefile)"


def format_report(report: Report) -> str:
    """Sortie humaine de `--check` : une ligne par écart (✅ rien à faire, ⚠️ appliqué sans
    décision, ❌ à trancher), les chemins délégués, le pin, le résumé final."""
    if report.est_gabarit:
        return f"✅ {GABARIT_MESSAGE}"
    pin = report.pin or "aucun (adoption)"
    lines = [f"ℹ️ app «{report.app}» — pin {pin}, gabarit {report.gabarit_version}"]
    origin = f"la version {report.pin}" if report.pin else "une version antérieure"
    lines += [f"⚠️ {rel} : absent — créé par --apply" for rel in report.copy_absent]
    lines += [f"⚠️ {rel} : base — " + (
        f"{_moved_note(rel, report.deplacements[rel])}{_retired_note(report.cibles_retirees) if rel == MAKEFILE else ''} ; le fichier revient à {origin} du gabarit, écrasé"
        if rel in report.deplacements else f"porte {origin} du gabarit, écrasé par --apply")
        for rel in report.copy_base]
    lines += [f"⚠️ {rel} : différent — " + (
        f"{_moved_note(rel, report.deplacements[rel])}{_retired_note(report.cibles_retirees) if rel == MAKEFILE else ''} ; puis le fichier est aligné par --apply "
        f"(identique au gabarit, ou fusion 3 voies sur {origin} ; en conflit, le reste part dans un fichier de l'app)"
        if rel in report.deplacements else
        f"fusion 3 voies par --apply (base : {origin}) — la spécificité de l'app est conservée, à déplacer ensuite ({APP_MK}, {OVERRIDE}, hooks Docker, .env)")
        for rel in report.copy_different if rel not in report.copy_refuses and rel not in report.copy_conflits]
    lines += [f"❌ {rel} : différent — conflit de fusion 3 voies (l'app et le gabarit ont modifié la même ligne) : "
              f"rien n'est écrit ; déplacer la spécificité ({APP_MK}, {OVERRIDE}, hooks Docker, .env) ou --accept {rel}"
              for rel in report.copy_conflits]
    lines += [f"❌ {rel} : différent — " + (
        f"{_moved_note(rel, report.deplacements[rel])} ; le reste : {report.raisons.get(rel, 'aucune base de fusion')}"
        + (_retired_note(report.cibles_retirees) if rel == MAKEFILE else "")
        if rel in report.deplacements else
        report.raisons.get(rel, "aucune base de fusion")
        + (_retired_note(report.cibles_retirees) + " ; aucune cible propre détectée — probablement un ancien Makefile du gabarit"
           if rel == MAKEFILE and report.cibles_retirees and rel not in report.deplacements else ""))
        + f" : refusé par --apply ; déplacer la spécificité ({APP_MK}, {OVERRIDE}, hooks Docker, .env) ou --accept {rel}"
        for rel in report.copy_refuses]
    lines += [f"⚠️ {rel} : à fusionner — lignes ou clés du gabarit manquantes, ajoutées par --apply"
              for rel in report.merge_a_fusionner]
    lines += [f"❌ {rel} : conflit — clé redéfinie par l'app et changée par le gabarit depuis le pin, "
              f"rien n'est écrit" for rel in report.merge_conflits]
    if report.generated_sync_a_regenerer:
        lines.append(f"⚠️ {LOCK_PATH} : à régénérer — npm install par --apply")
    if report.hub_app_cles_nouvelles:
        keys = ", ".join(map(str, report.hub_app_cles_nouvelles))
        lines.append(f"⚠️ {HUB_APP} : clés nouvelles du gabarit — {keys} (ajoutées par --apply)")
    if report.gabarit_only_presents:
        lines.append(f"❌ présent dans l'app alors que gabarit-seulement : {', '.join(report.gabarit_only_presents)} — "
                     f"{len(report.gabarit_only_presents)} fichier(s) jamais livré(s) à une app (reliquat d'une "
                     f"génération ancienne) ; retiré(s) de l'arbre par --apply, copiés sous "
                     f"{BACKUP_ROOT}/<horodatage>/{RETIRES_DIR}/")
    lines += [f"❌ {rel} : {why} — rien n'est écrit par --apply" for rel, why in report.refus_ecriture.items()]
    lines += [f"❌ manifeste invalide — {why} ; rien n'est écrit par --apply" for why in report.manifest_invalide]
    if report.copy_identique or report.merge_propres:
        lines.append(f"✅ {report.copy_identique} copie(s) identique(s), {report.merge_propres} fusion(s) propre(s)")
    lines += [f"ℹ️ {rel} : plus livré par le gabarit — conservé par l'app" for rel in report.retires]
    lines += _managed_lines(report.managed)
    lines += [f"ℹ️ {note}" for note in report.notes]
    if report.pin_en_retard:
        lines.append(f"ℹ️ pin en retard ({report.pin} < {report.gabarit_version}) — sans écart, rien à faire")
    if report.a_niveau:
        lines.append("✅ À niveau" + (" (pin en retard)" if report.pin_en_retard else ""))
    else:
        lines.append(f"❌ {report.nb_ecarts()} écart(s) actionnable(s)")
    return "\n".join(lines)


def report_to_json(report: Report) -> dict:
    """Schéma de `--json` (pour `hubctl`, R4) : les champs du rapport, clés en snake_case."""
    return asdict(report)


# ---------------------------------------------------------------------------
# --apply : résultat, copies pures (écrasement sûr, fusion 3 voies, refus, sauvegarde)
# ---------------------------------------------------------------------------

@dataclass
class ApplyResult:
    """Ce que `--apply` a fait — les chemins, par issue — et ce qu'il reste à décider.

    `changed` : au moins un fichier de l'app a été écrit ou retiré (`written`, posé par la
    primitive d'écriture ; le pin n'avance que alors).
    `complet` : tout est appliqué ET l'app est à niveau — aucun conflit, aucun refus, aucune
    fusion 3 voies conservant une spécificité (le fichier fusionné ≠ gabarit : exit 1, pin
    non avancé tant qu'un `--check` ne serait pas vert), lockfile régénéré ou non concerné,
    manifeste valide (exit 0) ; sinon exit 1. Les champs d'information ne changent pas ce calcul."""
    crees: list[str] = field(default_factory=list)
    ecrases: list[str] = field(default_factory=list)
    fusionnes: list[str] = field(default_factory=list)
    conflits: list[str] = field(default_factory=list)
    refuses: list[str] = field(default_factory=list)
    acceptes: list[str] = field(default_factory=list)
    deplaces_make: list[str] = field(default_factory=list)
    deplaces_compose: list[str] = field(default_factory=list)
    changed: bool = False
    backup_dir: Path | None = None
    lock: str | None = None
    lock_message: str = ""
    pin: str | None = None                                         # pin de l'app au début du run
    rappels: list[str] = field(default_factory=lambda: list(RAPPELS))
    # --- compléments d'information
    merge_fusionnes: list[str] = field(default_factory=list)
    merge_conflits: list[str] = field(default_factory=list)
    cles_ajoutees: list[str] = field(default_factory=list)
    pin_avance: bool = False
    pin_ecrits: list[str] = field(default_factory=list)            # fichiers écrits par l'avance du pin
    est_gabarit: bool = False
    journal: list[str] = field(default_factory=list)
    written: list[str] = field(default_factory=list)                # fichiers de l'app écrits ou retirés (hors pin)
    retires: list[str] = field(default_factory=list)                # GABARIT_ONLY retirés de l'app (copie sous retires/)
    cibles_retirees: list[str] = field(default_factory=list)        # cibles que le gabarit a retirées : non déplacées
    manifest_invalide: list[str] = field(default_factory=list)      # chemins refusés du manifeste : rien d'écrit
    accepts_inconnus: list[str] = field(default_factory=list)       # --accept d'un chemin qui n'avait rien à écraser

    def note(self, line: str) -> None:
        self.journal.append(line)

    @property
    def a_trancher(self) -> list[str]:
        """Chemins qui demandent une décision : conflits (3 voies et MERGE), refus, et fusions
        3 voies propres (la spécificité conservée est à déplacer, ou à `--accept`)."""
        return sorted(set(self.conflits) | set(self.merge_conflits) | set(self.refuses) | set(self.fusionnes))

    @property
    def a_trancher_inchanges(self) -> list[str]:
        """Parmi `a_trancher`, les fichiers laissés inchangés (conflit ou refus)."""
        return sorted(set(self.conflits) | set(self.merge_conflits) | set(self.refuses))

    @property
    def complet(self) -> bool:
        return not self.a_trancher and self.lock != IMPOSSIBLE and not self.manifest_invalide


def _protected(rel: str) -> bool:
    """Chemin que la voie des copies n'écrit jamais (NEVER_TOUCH, sauvegardes) : il appartient
    à l'app, ou passe par sa voie dédiée (`hub-app.yaml`, copie du manifeste)."""
    return rel in NEVER_TOUCH or rel.startswith(f"{BACKUP_ROOT}/")


def _merge_file(app_bytes: bytes, base: bytes, gab_bytes: bytes) -> tuple[bytes, int]:
    """`git merge-file -p` (ours = app, base = version d'origine, theirs = gabarit) sur trois
    copies jetables dans un dossier temporaire — rien n'est écrit dans l'app ni dans le
    gabarit. (fusion, code) : code 0 = propre, > 0 = nombre de conflits, < 0 = erreur
    (fichier binaire…). Les marqueurs nomment les côtés : `<<<<<<< app`, `>>>>>>> gabarit`."""
    with tempfile.TemporaryDirectory(prefix="sync-template-") as tmp:
        ours, origin, theirs = (Path(tmp) / name for name in ("app", "base", "gabarit"))
        for path, content in zip((ours, origin, theirs), (app_bytes, base, gab_bytes)):
            path.write_bytes(content)
        proc = subprocess.run(["git", "merge-file", "-p", "-L", "app", "-L", "base", "-L", "gabarit",
                               str(ours), str(origin), str(theirs)], capture_output=True)
    return proc.stdout, proc.returncode


RAISON_DEJA_FUSIONNE = ("fusion 3 voies déjà appliquée — ce qui reste est une spécificité de l'app")


def _why_refused(base: bytes | None, already_fused: bool = False) -> str:
    """Pourquoi une copie `different` est refusée : aucune base, rien à fusionner (le
    gabarit n'a pas changé le fichier depuis sa version d'origine), ou fusion déjà appliquée
    (ce qui reste est une spécificité de l'app)."""
    if base is None:
        return "aucune version du gabarit ne correspond à ce contenu"
    if already_fused:
        return RAISON_DEJA_FUSIONNE
    return ("le gabarit n'a pas changé ce fichier depuis sa version d'origine — la modification "
            "est une spécificité de l'app")


def _refusal_reason(app_root: Path, gabarit: Path, entry: dict, base_commit: str | None) -> str:
    return _plan_copy(app_root, gabarit, entry, base_commit, ())[2] or _why_refused(None)


def _plan_copy(app_root: Path, gabarit: Path, entry: dict, base_commit: str | None, accepted: Collection[str],
               app_bytes: bytes | None = None) -> tuple[str, bytes | None, str | None]:
    """La décision de `apply_copy`, sans rien écrire : (issue, contenu à écrire — None s'il n'y
    a rien à écrire, la fusion marquée pour `conflit` —, raison du refus). `app_bytes` :
    contenu à considérer pour le fichier de l'app (celui du disque par défaut — voir
    `copy_state`). Un chemin qui sort de l'app par un lien symbolique : `refuse`, rien écrit."""
    rel = entry["path"]
    if _protected(rel):
        return IDENTIQUE, None, None
    gab_bytes = _read_bytes(Path(gabarit) / rel)
    if gab_bytes is None:
        return IDENTIQUE, None, None                  # chemin que le gabarit ne livre plus
    if (why := _escape_reason(app_root, rel)) is not None:
        return REFUSE, None, why
    app_bytes = _read_bytes(Path(app_root) / rel) if app_bytes is None else app_bytes
    state, base = copy_state(app_root, gabarit, entry, base_commit, app_bytes)
    if state == ABSENT:
        return CREE, gab_bytes, None
    if state == IDENTIQUE:
        return IDENTIQUE, None, None
    if state == BASE:
        return ECRASE, gab_bytes, None
    if rel in accepted:
        return ACCEPTE, gab_bytes, None
    if base is None or base == gab_bytes:
        return REFUSE, None, _why_refused(base)
    merged, code = _merge_file(app_bytes, base, gab_bytes)
    if code != 0:
        return CONFLIT, merged, None
    if merged == app_bytes:
        return REFUSE, None, _why_refused(base, already_fused=True)   # la fusion n'apporte plus rien du gabarit
    return FUSIONNE, merged, None


def _apply_plan(app_root: Path, gabarit: Path, rel: str, issue: str, payload: bytes | None, backup_dir: Path) -> None:
    """Écrit la décision de `_plan_copy` : `cree` (avec le mode du gabarit), `ecrase`/`fusionne`/
    `accepte` (après sauvegarde : copie + diff), `conflit` (rien dans l'app, la fusion marquée
    sous `backup_dir/<path>.conflit`) ; `identique`/`refuse` : rien."""
    if payload is None or issue == IDENTIQUE:
        return
    app_path = Path(app_root) / rel
    if issue == CREE:
        _write_file(app_path, payload, mode_from=Path(gabarit) / rel)
    elif issue == CONFLIT:
        marked = backup_dir / f"{rel}.conflit"
        marked.parent.mkdir(parents=True, exist_ok=True)
        marked.write_bytes(payload)
    else:
        _backup_and_write(app_path, backup_dir, rel, payload)


def apply_copy(app_root: Path, gabarit: Path, entry: dict, base_commit: str | None, accepted: Collection[str],
               backup_dir: Path) -> str:
    """Applique le gabarit à la copie pure `entry["path"]` de l'app, selon `_plan_copy`.

    `cree` : absente, elle prend le fichier du gabarit (avec son mode). `identique` : rien à
    faire. `ecrase` : l'app porte une version passée du gabarit, sans y avoir touché — le
    fichier courant la remplace (sauvegardé). `fusionne` : l'app et le gabarit ont modifié le
    fichier depuis la version d'origine — `git merge-file -p`, ours = app, base = version du
    pin (`base_commit` : None sans pin, la base vient alors du contenu), theirs = gabarit ;
    écrit, sauvegardé — la spécificité de l'app est conservée : le fichier reste ≠ gabarit.
    `conflit` : la fusion échoue — rien n'est écrit dans l'app, la fusion marquée est proposée
    sous `backup_dir/<path>.conflit`. `refuse` : sans base, rien à fusionner, fusion déjà
    appliquée, ou chemin qui sort de l'app par un lien symbolique — rien n'est écrit.
    `accepte` : `path in accepted` — la version du gabarit l'emporte, l'ancien fichier est
    sauvegardé. Chaque écriture d'un fichier existant est précédée de sa sauvegarde
    (`backup_dir/<path>` + `.diff`). Chemins protégés et non livrés : `identique`, sans
    effet."""
    issue, payload, _ = _plan_copy(app_root, gabarit, entry, base_commit, accepted)
    _apply_plan(app_root, gabarit, entry["path"], issue, payload, backup_dir)
    return issue


def _copies_to_apply(entries: list[dict]) -> list[dict]:
    """Les copies pures que `--apply` peut écrire : ni déléguées, ni protégées, ni la copie
    du manifeste (c'est le pin)."""
    return [entry for entry in entries if entry.get("class") == COPY and not entry.get("managed_by")
            and entry["path"] != MANIFEST_NAME and not _protected(entry["path"])]


# ---------------------------------------------------------------------------
# Extracteur de spécificités (mode adoption) : Makefile → app.mk, compose → override
# ---------------------------------------------------------------------------

APP_MK_HEADER = "# Cibles propres à l'app — inclus par le Makefile gabarit (-include app.mk)"
_RE_TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(?!\s*[=:])")     # `cible:` — ni `VAR = x` ni `VAR := x`
_RE_APP_MK_INCLUDE = re.compile(r"^-?include\s+[^\n]*\bapp\.mk\b", re.MULTILINE)
COMPOSE_KEYS = ("services", "volumes", "networks", "configs")
EXTRACTED_FILES = (MAKEFILE, COMPOSE)


@dataclass
class Extraction:
    """Ce que l'extracteur fera d'un fichier `different` (simulation sans écriture, ou plan
    appliqué) : spécificités déplacées, cibles que le gabarit a retirées (non déplacées),
    lignes restantes, état du fichier restant face au gabarit et sa base."""

    moves: list[str] = field(default_factory=list)
    retirees: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    state: str = DIFFERENT
    base: bytes | None = None

    @property
    def remaining_bytes(self) -> bytes:
        return "\n".join(self.remaining).encode("utf-8")


def _predict_extraction(app_root: Path, gabarit: Path, entry: dict, base_commit: str | None) -> Extraction:
    """Simulation, sans rien écrire, de ce que l'extracteur fera d'un `Makefile` /
    `docker-compose.yml` `different` (`--check`). `moves` vide quand rien ne sera déplacé —
    Makefile du gabarit sans `-include app.mk`, ou qui resterait refusé après extraction : le
    rapport garde alors l'état brut du fichier. Le compose, lui, fusionne nativement
    l'override : ses entrées partent quoi qu'il arrive."""
    rel = entry["path"]
    plan = Extraction()
    try:
        gab_text = (Path(gabarit) / rel).read_text(encoding="utf-8")
        app_text = (Path(app_root) / rel).read_text(encoding="utf-8")
        if rel == MAKEFILE:
            plan.retirees = _retired_targets(gabarit, app_text, gab_text, base_commit)
            plan.moves, plan.remaining, _, _ = _plan_makefile(app_text, gab_text, plan.retirees)
            if plan.moves and not _RE_APP_MK_INCLUDE.search(gab_text):
                plan.moves = []
        else:
            moved, plan.remaining = _plan_compose(app_text, yaml.safe_load(gab_text) or {}, gab_text)
            plan.moves = [path for path, _, _ in moved]
        if not plan.moves:
            plan.remaining = []
            return plan
        plan.state, plan.base = copy_state(app_root, gabarit, entry, base_commit, app_bytes=plan.remaining_bytes)
    except (OSError, ValueError, TypeError, AttributeError) + ((yaml.YAMLError,) if yaml is not None else ()):
        plan.moves, plan.remaining = [], []
        return plan
    if rel == MAKEFILE and plan.state == DIFFERENT and (plan.base is None or plan.base == _read_bytes(Path(gabarit) / rel)):
        plan.moves, plan.remaining = [], []                 # refusé après extraction : rien ne sera déplacé
    return plan


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _makefile_blocks(lines: list[str]) -> dict[str, tuple[int, int]]:
    """Nom de cible → (début, fin) de son bloc dans `lines` (fin exclusive) : commentaires
    attenants au-dessus, ligne de cible, recette (lignes de tabulation, avec les lignes vides
    et commentaires qu'elle enjambe, et ses continuations). Ni les cibles spéciales (`.PHONY`)
    ni les variables (`VAR = x`, `VAR := x`)."""
    blocks: dict[str, tuple[int, int]] = {}
    for index, line in enumerate(lines):
        match = _RE_TARGET.match(line)
        if not match or line.startswith("."):
            continue
        start = index
        while start > 0 and lines[start - 1].startswith("#"):
            start -= 1
        end = index + 1
        while end < len(lines):
            if lines[end].startswith("\t") or lines[end - 1].endswith("\\"):
                end += 1
                continue
            lookahead = end                                # ligne vide ou commentaire : à la recette si une tabulation suit
            while lookahead < len(lines) and (not lines[lookahead].strip() or lines[lookahead].startswith("#")):
                lookahead += 1
            if lookahead < len(lines) and lines[lookahead].startswith("\t"):
                end = lookahead + 1
                continue
            break
        blocks[match.group(1)] = (start, end)
    return blocks


# --- séparateurs autour des régions retirées (I4) ---------------------------------------------

def _normalize_separators(lines: list[str], removed: set[int], wanted: str | None = None,
                          blank_after_key: bool = False) -> list[str]:
    """Lignes sans les régions `removed`, séparateurs normalisés autour de chacune (I4) : là
    où la région avait au moins une ligne vide adjacente, exactement une — ni zéro ni deux —
    (`blank_after_key` : zéro quand la ligne gardée qui précède est une clé `…:`, style du
    compose du gabarit) ; aucune ligne vide en tête, exactement un retour à la ligne final.
    `wanted` : le texte du gabarit — quand la disposition était ambiguë (cible collée des
    deux côtés : le séparateur du gabarit a-t-il été mangé ?), la variante qui le reproduit
    est préférée."""

    # segments de lignes gardées ; par jonction : (ligne gardée qui précède, lignes vides
    # adjacentes à la région — avant + après). Les vides adjacentes n'étaient que le séparateur.
    segments: list[list[str]] = [[]]
    junctions: list[tuple[str, int]] = []
    index, total = 0, len(lines)
    while index < total:
        if index in removed:
            index += 1
            adjacent = 0
            while index < total and (index in removed or not lines[index].strip()):
                if not lines[index].strip():
                    adjacent += 1
                index += 1
            segment = segments[-1]
            while segment and not segment[-1].strip():
                segment.pop()
                adjacent += 1
            if segment:
                junctions.append((segment[-1], adjacent))
                segments.append([])
            continue
        segments[-1].append(lines[index])
        index += 1
    defaults = [0 if blank_after_key and _is_key_line(previous) else int(bool(adjacent))
                for previous, adjacent in junctions]

    def materialize(counts: Sequence[int]) -> list[str]:
        out: list[str] = []
        for position, segment in enumerate(segments):
            out.extend(segment)
            if position < len(counts):
                out.extend([""] * counts[position])
        while out and not out[0].strip():
            out.pop(0)
        while out and not out[-1].strip():
            out.pop()
        if out:
            out.append("")
        return out

    default = materialize(defaults)
    if wanted is None or "\n".join(default) == wanted or not junctions or len(junctions) > 4:
        return default
    for counts in product((0, 1, 2), repeat=len(junctions)):
        if list(counts) == defaults:
            continue
        candidate = materialize(counts)
        if "\n".join(candidate) == wanted:
            return candidate
    return default


def _is_key_line(line: str) -> bool:
    """Ligne de clé YAML de bloc (`services:`, `  worker:`) — ni scalaire ni commentaire."""
    stripped = line.rstrip()
    return bool(stripped) and stripped.endswith(":") and not stripped.lstrip().startswith("#")


# --- portée de l'extracteur Makefile (I5, I6) --------------------------------------------------

_RE_VARIABLE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?::=|::=|\?=|\+=|=)")
_RE_PHONY = re.compile(r"^\.PHONY\s*:")
_RE_REF = re.compile(r"\$(?:\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)|\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\})")


def _continued(lines: list[str], start: int) -> int:
    """Fin (exclusive) d'une ligne et de ses continuations (antislash en fin de ligne)."""
    end = start + 1
    while end < len(lines) and lines[end - 1].rstrip().endswith("\\"):
        end += 1
    return end


def _variable_spans(lines: list[str]) -> dict[str, tuple[int, int]]:
    """Nom de variable → (début, fin) de sa définition (`VAR = x`, `VAR := x`, `VAR ?= x`,
    `VAR += x`, avec ses continuations) ; la première définition l'emporte."""
    spans: dict[str, tuple[int, int]] = {}
    for index, line in enumerate(lines):
        match = _RE_VARIABLE.match(line)
        if match and match.group(1) not in spans:
            spans[match.group(1)] = (index, _continued(lines, index))
    return spans


def _refs(text: str) -> set[str]:
    """Noms des variables référencées par `$(NOM)` ou `${NOM}` dans `text`."""
    return {match.group(1) or match.group(2) for match in _RE_REF.finditer(text)}


def _retired_targets(gabarit: Path, app_text: str, gabarit_makefile: str, base_commit: str | None) -> list[str]:
    """Cibles de l'app absentes du Makefile courant du gabarit que le gabarit a portées puis
    retirées (`sync-hub-tooling`, `refresh-design-seed`…) : présentes dans le Makefile du pin
    (`git show <base_commit>:Makefile`) ; sans pin, dans son historique
    (`git log --all -S'<cible>:' -- Makefile`). Ce ne sont pas des spécificités de l'app :
    elles partent avec l'ancien Makefile, jamais dans `app.mk`."""
    app_targets = _makefile_blocks(app_text.split("\n"))
    gabarit_targets = set(_makefile_blocks(gabarit_makefile.split("\n")))
    outsiders = [name for name in app_targets if name not in gabarit_targets]
    if not outsiders:
        return []
    retired: set[str] = set()
    if base_commit:
        shown = _git(gabarit, "show", f"{base_commit}:{MAKEFILE}")
        if shown is not None:
            retired |= {name for name in outsiders
                        if name in _makefile_blocks(shown.decode("utf-8", errors="replace").split("\n"))}
    else:
        for name in outsiders:
            if _git(gabarit, "log", "--all", "--format=%H", "--pickaxe-regex", f"-S^{re.escape(name)}:", "--", MAKEFILE):
                retired.add(name)
    return [name for name in outsiders if name in retired]


def _plan_phony(lines: list[str], moves: Collection[str], dropped: Collection[str]) -> tuple[list[str], set[int]]:
    """Entrées `.PHONY` propres aux cibles déplacées : retirées de la déclaration du Makefile
    — ligne par ligne, mise en page du gabarit conservée, une ligne devenue vide part — et
    rendues pour `app.mk` ; les entrées des cibles retirées par le gabarit partent aussi.
    `lines` est modifié en place. (entrées propres, dans l'ordre ; indices de lignes supprimées)"""
    own: list[str] = []
    removed: set[int] = set()
    for index, line in enumerate(lines):
        if not _RE_PHONY.match(line):
            continue
        for position in range(index, _continued(lines, index)):
            body = lines[position].split(":", 1)[1] if position == index else lines[position]
            backslash = body.rstrip().endswith("\\")
            tokens = body.replace("\\", "").split()
            kept = [token for token in tokens if token not in dropped]
            if len(kept) == len(tokens):
                continue                                   # rien à retirer sur cette ligne : telle quelle
            own.extend(token for token in tokens if token in moves and token not in own)
            if not kept:
                removed.add(position)
                continue
            prefix = ".PHONY:" if position == index else lines[position][:_indent(lines[position])]
            lines[position] = (prefix + " " if position == index else prefix) + " ".join(kept) + (" \\" if backslash else "")
    return own, removed


def _plan_makefile(text: str, gabarit_makefile: str, retired: Collection[str] = ()
                   ) -> tuple[list[str], list[str], list[list[str]], list[str]]:
    """(cibles à déplacer, lignes restantes du Makefile, blocs déplacés — lignes telles
    quelles, `.PHONY` en tête —, cibles retirées par le gabarit). Ce qui part vers `app.mk` :
    chaque cible absente du gabarit et non retirée par lui, avec ses commentaires attenants et
    sa recette ; les variables de l'app (nom absent du gabarit) qu'elle référence — `$(VAR)`,
    `${VAR}`, y compris par une autre variable déplacée — avec leur commentaire d'introduction ;
    les entrées `.PHONY` propres, en une ligne. Les cibles que le gabarit a retirées
    (`retired`) ne sont pas déplacées : elles partent avec l'ancien Makefile. Les séparateurs
    autour de chaque région retirée sont normalisés (`_normalize_separators`) : le fichier
    restant est celui du gabarit, byte à byte, quand l'app = gabarit + spécificités."""
    lines = text.split("\n")
    blocks = _makefile_blocks(lines)
    gabarit_targets = set(_makefile_blocks(gabarit_makefile.split("\n")))
    outsiders = [name for name in blocks if name not in gabarit_targets]
    retirees = [name for name in outsiders if name in set(retired)]
    moves = [name for name in outsiders if name not in set(retired)]
    removed: set[int] = set()
    chunks: list[list[str]] = []
    for name in moves:
        start, end = blocks[name]
        chunks.append(lines[start:end])
        removed.update(range(start, end))
    # variables de l'app référencées par les cibles déplacées (fermeture transitive)
    app_vars = _variable_spans(lines)
    gabarit_vars = set(_variable_spans(gabarit_makefile.split("\n")))
    pending = _refs("\n".join("\n".join(chunk) for chunk in chunks))
    moved: list[str] = []
    while pending:
        name = pending.pop()
        if name in moved or name in gabarit_vars or name not in app_vars:
            continue                                   # variable du gabarit, ou automatique ($@, $(MAKE)…)
        moved.append(name)
        pending |= _refs("\n".join(lines[app_vars[name][0]:app_vars[name][1]]))
    spans: list[list[int]] = []                            # [top, fin) — variables contiguës : un seul bloc
    for name in sorted(moved, key=lambda candidate: app_vars[candidate][0]):
        start, end = app_vars[name]
        while start > 0 and lines[start - 1].startswith("#"):
            start -= 1                                   # commentaire d'introduction de la variable
        if spans and spans[-1][1] == start:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    var_chunks = [lines[top:end] for top, end in spans]
    for top, end in spans:
        removed.update(range(top, end))
    phony_own, phony_removed = _plan_phony(lines, set(moves), set(moves) | set(retirees))
    removed |= phony_removed
    remaining = _normalize_separators(lines, removed, wanted=gabarit_makefile)
    if phony_own:
        var_chunks.insert(0, [".PHONY: " + " ".join(phony_own)])
    return moves, remaining, var_chunks + chunks, retirees


def extract_makefile(app_root: Path, gabarit_makefile: str, backup_dir: Path | None = None,
                     retired: Collection[str] = ()) -> list[str]:
    """Cibles du `Makefile` de l'app absentes de celui du gabarit (et non retirées par lui) :
    bloc complet (commentaires attenants, recette), variables référencées et entrées
    `.PHONY` propres retirés du Makefile et ajoutés à `app.mk` — créé avec son en-tête s'il
    est absent, jamais écrasé (ajout en fin). Retourne les noms des cibles déplacées, dans
    l'ordre du Makefile ; le Makefile est ensuite remplacé par celui du gabarit, qui finit
    par `-include app.mk` (voir `_extract_specificities`). L'ancien Makefile est sauvegardé
    quand `backup_dir` est donné."""
    path = Path(app_root) / MAKEFILE
    if not path.is_file():
        return []
    moves, remaining, chunks, _ = _plan_makefile(path.read_text(encoding="utf-8"), gabarit_makefile, retired)
    if not moves:
        return []
    new_makefile = "\n".join(remaining)
    if backup_dir is not None:
        _write_diff(_save_original(path, backup_dir, MAKEFILE), new_makefile, MAKEFILE)   # l'original → extrait
    app_mk = Path(app_root) / APP_MK
    blocks = [block for block in ("\n".join(chunk) for chunk in chunks) if block]
    # la ligne .PHONY : en tête des blocs déplacés, jamais perdue parmi les cibles
    phony = [block for block in blocks if _RE_PHONY.match(block.split("\n")[0])]
    targets = [block for block in blocks if block not in phony]
    addition = "\n\n".join(phony + targets) + "\n"
    if app_mk.is_file():
        current = app_mk.read_text(encoding="utf-8")
        new_text = (current if current.endswith("\n") else current + "\n") + "\n" + addition
        if backup_dir is not None:
            _write_diff(_save_original(app_mk, backup_dir, APP_MK), new_text, APP_MK)
    else:
        new_text = APP_MK_HEADER + "\n\n" + addition
    _write_file(app_mk, new_text)
    _write_file(path, new_makefile)
    return moves


def _yaml_mapping(text: str) -> yaml.Node | None:
    """Racine (MappingNode) du YAML, avec ses marques de lignes ; None si illisible ou
    si ce n'est pas un mapping."""
    if yaml is None:
        return None
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return None
    return root if isinstance(root, yaml.MappingNode) else None


def _node_span(key_line: int, value: yaml.Node, lines: list[str]) -> tuple[int, int]:
    """(début = ligne de la clé, fin exclusive) des lignes d'une entrée, vues par
    `yaml.compose` : un scalaire tient sur la ligne de la clé (`{}` n'est pas un scalaire,
    une valeur vide ou en flux l'est) ou descend en dessous (bloc) ; une collection
    s'arrête là où commence l'entrée suivante. Les lignes vides ou de commentaire en fin de
    bloc restent au fichier : elles séparent ou introduisent l'entrée suivante. Les
    commentaires qui introduisent l'entrée (même indentation, juste au-dessus) partent avec
    elle."""
    start = key_line
    if isinstance(value, yaml.ScalarNode):
        end = value.end_mark.line + 1
    else:
        end = value.end_mark.line
        if end == start:                                   # collection sur la ligne de la clé : `clé: {}`
            end = start + 1
    while end - 1 > start and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
        end -= 1
    while start > 0 and lines[start - 1].lstrip().startswith("#") and _indent(lines[start - 1]) >= _indent(lines[start]):
        start -= 1                                         # commentaire introduisant l'entrée
    return start, end


def _plan_compose(text: str, gabarit_compose: dict, gabarit_text: str | None = None
                  ) -> tuple[list[tuple[str, list[str], int]], list[str]]:
    """(entrées déplacées — (chemin `clé/nom`, lignes telles quelles, colonne de la clé) —,
    lignes restantes du compose). Parmi `services`, `volumes`, `networks`, `configs`, les
    entrées de l'app absentes du gabarit quittent le fichier ; une section qui devient vide
    part avec sa clé. Le reste du fichier reste byte-identique : autour de chaque entrée
    retirée, les séparateurs sont normalisés (`_normalize_separators`, style du gabarit : pas
    de ligne vide sous une clé) — ni doublés ni perdus ; `gabarit_text` : le compose du
    gabarit, dont la variante ambiguë qui le reproduit est préférée."""
    root = _yaml_mapping(text)
    lines = text.split("\n")
    if root is None:
        return [], lines
    moved: list[tuple[str, list[str], int]] = []
    removed: set[int] = set()
    for key_node, value_node in root.value:
        if key_node.value not in COMPOSE_KEYS or not isinstance(value_node, yaml.MappingNode):
            continue
        known = gabarit_compose.get(key_node.value) or {}
        taken = []
        for entry_key, entry_value in value_node.value:
            if entry_key.value in known:
                continue
            start, end = _node_span(entry_key.start_mark.line, entry_value, lines)
            removed.update(range(start, end))
            taken.append((f"{key_node.value}/{entry_key.value}", lines[start:end], entry_key.start_mark.column))
        if value_node.value and len(taken) == len(value_node.value):
            removed.update(range(key_node.start_mark.line, key_node.start_mark.line + 1))
        moved.extend(taken)
    remaining = _normalize_separators(lines, removed, wanted=gabarit_text, blank_after_key=True) if removed else lines
    return moved, remaining


def _reindent(block: list[str], shift: int) -> list[str]:
    """Lignes décalées de `shift` colonnes (les vides restent vides)."""
    if shift == 0:
        return list(block)
    if shift > 0:
        return [" " * shift + line if line.strip() else line for line in block]
    return [line[-shift:] if line.strip() and line.startswith(" " * -shift) else line for line in block]


def _merge_into_override(current: str, moved: list[tuple[str, list[str], int]]) -> str | None:
    """Les lignes déplacées rejoignent `docker-compose.override.yml` sous les mêmes clés :
    ajoutées à la fin d'une section existante, ré-indentées à son style ; une section nouvelle
    est ajoutée en fin de fichier. Une entrée que l'override porte déjà l'emporte (rien n'est
    ajouté). Le texte existant n'est pas réécrit : ses commentaires restent. None si
    l'override n'est pas un mapping (rien n'est déplacé)."""
    lines = current.split("\n") if current else []
    root = _yaml_mapping(current) if current else None
    if current and root is None:
        return None
    style = next((entry_key.start_mark.column for _, value in root.value if isinstance(value, yaml.MappingNode)
                  and value.value for entry_key, _ in value.value), 2) if root else 2
    sections: dict[str, list[list[str]]] = {}
    for path, block, column in moved:
        key, name = path.split("/", 1)
        present = any(k.value == key and isinstance(v, yaml.MappingNode) and any(e.value == name for e, _ in v.value)
                      for k, v in root.value) if root else False
        if not present:
            sections.setdefault(key, []).append((block, column))
    if not sections:
        return current
    for key, blocks in sections.items():
        node = next(((k, v) for k, v in root.value if k.value == key), None) if root else None
        if node is not None:
            key_node, value_node = node
            if isinstance(value_node, yaml.MappingNode) and value_node.value:
                target = value_node.value[0][0].start_mark.column
                insertion = min(value_node.end_mark.line, len(lines))
                while insertion > 0 and insertion < len(lines) and not lines[insertion - 1].strip():
                    insertion -= 1
            else:                                          # `clé: {}` ou vide : passe au style bloc
                target = style
                insertion = key_node.start_mark.line + 1
                lines[insertion - 1] = lines[insertion - 1].split(":", 1)[0] + ":"
            lines[insertion:insertion] = [line for block, column in blocks for line in _reindent(block, target - column)]
        else:                                  # section nouvelle : en fin de fichier, séparée par une ligne vide
            body = lines[:-1] if lines and lines[-1] == "" else lines
            while body and not body[-1].strip():
                body.pop()
            if body:
                body.append("")
            body.append(f"{key}:")
            body.extend(line for block, column in blocks for line in _reindent(block, style - column))
            lines = body + [""]
    text = "\n".join(lines)
    return text if not text or text.endswith("\n") else text + "\n"


def extract_compose(app_root: Path, gabarit_compose: dict, backup_dir: Path | None = None,
                    gabarit_text: str | None = None) -> list[str]:
    """Parmi `services`, `volumes`, `networks`, `configs` : les entrées du `docker-compose.yml`
    de l'app absentes de celui du gabarit (nom de volume historique compris) sont retirées du
    compose — leurs lignes, telles quelles — et écrites dans `docker-compose.override.yml`,
    créé ou fusionné (`_merge_into_override`) ; compose fusionne nativement l'override.
    Retourne les chemins déplacés (`services/worker`, `volumes/pg_historique`…) ; [] si rien
    n'est à déplacer ou si l'override n'est pas un mapping (rien n'est touché)."""
    path = Path(app_root) / COMPOSE
    if not path.is_file() or not isinstance(gabarit_compose, dict):
        return []
    moved, remaining = _plan_compose(path.read_text(encoding="utf-8"), gabarit_compose, gabarit_text)
    if not moved:
        return []
    override = Path(app_root) / OVERRIDE
    new_override = _merge_into_override(override.read_text(encoding="utf-8") if override.is_file() else "", moved)
    if new_override is None:
        return []
    if backup_dir is not None:
        _write_diff(_save_original(path, backup_dir, COMPOSE), "\n".join(remaining), COMPOSE)   # l'original → extrait
        if override.is_file():
            _write_diff(_save_original(override, backup_dir, OVERRIDE), new_override, OVERRIDE)
    _write_file(override, new_override)
    _write_file(path, "\n".join(remaining))
    return [path for path, _, _ in moved]


def _extract_specificities(res: ApplyResult, app_root: Path, gabarit: Path, entries: list[dict],
                           base_commit: str | None, accepted: Collection[str], backup: Path) -> None:
    """Mode adoption (spec §7.1) : `Makefile` ou `docker-compose.yml` `different`, ce qui est
    propre à l'app part vers `app.mk` / `docker-compose.override.yml` avant que le fichier de
    base ne soit remplacé (journalisé). Rien n'est déplacé pour un Makefile qui resterait
    bloqué après extraction (refusé ou en conflit : l'ancien, qui n'inclut pas `app.mk`,
    perdrait ses cibles — l'issue est simulée à blanc) ou lorsque le Makefile du gabarit
    n'inclut pas `app.mk`. Les cibles que le gabarit a retirées ne sont pas déplacées
    (`cibles_retirees`). Un chemin (source ou destination) qui sort de l'app par un lien
    symbolique : rien n'est écrit. Le compose, lui, fusionne nativement l'override : ses
    entrées peuvent partir quoi qu'il arrive."""
    by_path = {entry["path"]: entry for entry in entries}
    for rel in (MAKEFILE, COMPOSE):
        entry = by_path.get(rel)
        if not entry or entry.get("class") != COPY or entry.get("managed_by") or _protected(rel):
            continue
        app_path, gab_path = app_root / rel, gabarit / rel
        if not app_path.is_file() or not gab_path.is_file():
            continue
        if copy_state(app_root, gabarit, entry, base_commit)[0] != DIFFERENT:
            continue
        destination = APP_MK if rel == MAKEFILE else OVERRIDE
        escape = _escape_reason(app_root, rel) or _escape_reason(app_root, destination)
        if escape:
            res.note(f"⚠ {rel} non extrait — {escape} ({destination}) ; le fichier suit sa voie de copie")
            continue
        try:
            gab_text = gab_path.read_text(encoding="utf-8")
            app_text = app_path.read_text(encoding="utf-8")
            if rel == MAKEFILE:
                retirees = _retired_targets(gabarit, app_text, gab_text, base_commit)
                if retirees:
                    res.cibles_retirees.extend(retirees)
                    res.note(f"↩ cible(s) retirée(s) par le gabarit, non déplacée(s) — elles partent avec "
                             f"l'ancien Makefile (sauvegardé) : {', '.join(retirees)}")
                moves, remaining, _, _ = _plan_makefile(app_text, gab_text, retirees)
                if not moves:
                    continue
                includes = bool(_RE_APP_MK_INCLUDE.search(gab_text))
                issue, _, _ = _plan_copy(app_root, gabarit, entry, base_commit, accepted,
                                         app_bytes="\n".join(remaining).encode("utf-8"))
                if not includes or issue in (REFUSE, CONFLIT):
                    why = ("le Makefile du gabarit n'inclut pas app.mk" if not includes
                           else f"le Makefile resterait « {issue} » après extraction")
                    res.note(f"⚠ {rel} : cible(s) non déplacée(s) ({', '.join(moves)}) — {why} ; "
                             f"à ramener à la main dans {APP_MK}, ou --accept {rel}")
                    continue
                moved = extract_makefile(app_root, gab_text, backup, retirees)
                res.deplaces_make.extend(moved)
                res.journal.extend(f" ↪ déplacé vers app.mk : {name}" for name in moved)
            else:
                moved = extract_compose(app_root, yaml.safe_load(gab_text) or {}, backup, gab_text)
                res.deplaces_compose.extend(moved)
                res.journal.extend(f" ↪ déplacé vers {OVERRIDE} : {path}" for path in moved)
        except (OSError, ValueError, TypeError, AttributeError) + ((yaml.YAMLError,) if yaml is not None else ()) as exc:
            res.note(f"⚠ extracteur : {rel} non traité — {exc}")
            continue
        if moved:
            res.changed = True


def _remove_gabarit_only(res: ApplyResult, app_root: Path, entries: list[dict], backup: Path) -> None:
    """Fichiers de classe GABARIT_ONLY présents dans l'app — reliquats d'une génération ancienne
    (`INITIALISE.*`, `ACTIONS/*/INITIALISE.*`, tests de scaffold…) : retirés de l'arbre.
    C'est le seul cas où l'outil retire un fichier, après copie sous `backup/retires/<chemin>`.
    Un chemin qui sort de l'app par un lien symbolique : refusé, rien écrit."""
    for entry in entries:
        rel, cls = entry["path"], entry.get("class")
        if cls != GABARIT_ONLY or entry.get("managed_by") or _protected(rel):
            continue
        path = Path(app_root) / rel
        if not (path.exists() or path.is_symlink()):
            continue
        why = _escape_reason(app_root, rel)
        if why is None and not path.is_file():
            why = "pas un fichier ordinaire : rien écrit"
        if why:
            res.refuses.append(rel)
            res.note(f"⛔ refusé : {rel} — {why} (gabarit-seulement, présent dans l'app)")
            continue
        saved = backup / RETIRES_DIR / rel
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, saved)
        path.unlink()
        res.retires.append(rel)
        _written.add(path)
        res.note(f"🗑 retiré — gabarit-seulement, jamais livré à une app (copie sous "
                 f"{BACKUP_ROOT}/{backup.name}/{RETIRES_DIR}/) : {rel}")


def apply_all(app_root: Path, gabarit: Path | None = None, env: Mapping[str, str] = os.environ,
              accepted: Collection[str] = (), accept_all: bool = False) -> ApplyResult:
    """Met l'app à niveau du gabarit (spec §7.1) et rend compte, chemin par chemin.

    Les copies pures passent par `apply_copy` (écrasement sûr, fusion 3 voies sur la base de
    la version épinglée, refus). `--accept-all` n'accepte que les refus — sans base, ou rien
    à fusionner ; un conflit demande `--accept <chemin>`, fichier par fichier. Une fusion 3
    voies propre conserve la spécificité de l'app : le fichier reste ≠ gabarit, le run sort en
    1 et le pin n'avance pas — déplacer la spécificité puis relancer, ou `--accept`. Jamais
    touchés : SKELETON, GENERATED_ONCE, `managed_by`, les chemins de `NEVER_TOUCH`. Les
    fichiers GABARIT_ONLY présents dans l'app sont retirés (sauvegarde sous `retires/`).
    Sauvegarde de tout remplacement sous `.sync-template/<horodatage>/` (créé à la première) ;
    aucun commit. Rien n'est écrit à travers un lien symbolique (fichier ou dossier parent) :
    refus nommé. Checkout du gabarit incohérent avec le pin, `.sync-template` lien symbolique :
    `CheckoutIncoherent` / `EcritureRefusee`, rien écrit. `gabarit` absent : `find_gabarit`
    (`HUBTEMPLATE_DIR`, sinon remontée). Lève `GabaritIntrouvable`."""
    app_root = Path(app_root).resolve()
    res = ApplyResult()
    _written.clear()
    if is_gabarit_root(app_root):
        res.est_gabarit = True
        return res
    gabarit = Path(gabarit) if gabarit is not None else find_gabarit(app_root, env)
    try:
        manifest = load_manifest(app_root, gabarit)
    except ManifesteInvalide as exc:
        res.manifest_invalide = list(exc.offenders)
        res.note(f"❌ manifeste invalide — rien n'est écrit : {' ; '.join(res.manifest_invalide)}")
        return res
    reason = checkout_incoherent(manifest, gabarit)
    if reason:
        raise CheckoutIncoherent(reason)
    if (app_root / BACKUP_ROOT).is_symlink():
        raise EcritureRefusee(f"{app_root / BACKUP_ROOT} : {RAISON_LIEN} (dossier des sauvegardes)")
    entries = deliverables(manifest, gabarit)
    rules = merge_rules(manifest, gabarit)
    base_commit = gabarit_commit_for_version(gabarit, manifest["pin"]) if has_pin(manifest) else None
    res.pin = manifest["pin"]
    copies = _copies_to_apply(entries)
    backup = app_root / BACKUP_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    accepted = set(accepted)
    if accept_all:                      # les refus seulement : sans base, ou rien à fusionner
        for entry in copies:
            state, base = copy_state(app_root, gabarit, entry, base_commit)
            if state == DIFFERENT and (base is None or base == _read_bytes(gabarit / entry["path"])):
                accepted.add(entry["path"])
    _remove_gabarit_only(res, app_root, entries, backup)
    _extract_specificities(res, app_root, gabarit, entries, base_commit, accepted, backup)
    pin = manifest["pin"]
    for entry in copies:
        rel = entry["path"]
        issue, payload, why = _plan_copy(app_root, gabarit, entry, base_commit, accepted)
        if issue == CREE:
            res.crees.append(rel)
            res.note(f"✅ créé : {rel}")
        elif issue == ECRASE:
            res.ecrases.append(rel)
            origin = f"la version {pin}" if pin else "une version antérieure"
            res.note(f"♻️ écrasé — l'app portait {origin} du gabarit : {rel}")
        elif issue == FUSIONNE:
            res.fusionnes.append(rel)
            res.note(f"🔀 fusionné (3 voies, base : version {pin} du gabarit) : {rel} — la spécificité "
                     f"de l'app est conservée (voir le bilan)")
        elif issue == ACCEPTE:
            res.acceptes.append(rel)
            res.note(f"✅ accepté — la version du gabarit l'emporte : {rel}")
        elif issue == CONFLIT:
            res.conflits.append(rel)
            res.note(f"❌ conflit : {rel} — fichier inchangé ; déplacer la spécificité ({APP_MK}, {OVERRIDE}, "
                     f"hooks Docker, .env) ou l'écraser sciemment : --accept {rel}")
        elif issue == REFUSE:
            res.refuses.append(rel)
            res.note(f"⛔ refusé : {rel} — {why or _refusal_reason(app_root, gabarit, entry, base_commit)} ; "
                     f"déplacer la spécificité ({APP_MK}, {OVERRIDE}, hooks Docker, .env) ou --accept {rel}")
        _apply_plan(app_root, gabarit, rel, issue, payload, backup)
    res.accepts_inconnus = sorted(accepted - set(res.acceptes))
    for rel in res.accepts_inconnus:
        res.note(f"⚠ --accept {rel} : rien à écraser sous ce chemin — inconnu du manifeste, ou copie non "
                 f"refusée et non en conflit ; option ignorée")
    _apply_merges(res, app_root, gabarit, entries, rules, base_commit, backup)
    _apply_lock(res, app_root, entries, backup)
    _apply_hub_app_keys(res, app_root, gabarit, entries, backup)
    res.written = sorted(path.relative_to(app_root).as_posix() for path in _written
                         if path.is_relative_to(app_root))
    res.changed = res.changed or bool(res.written)
    if res.changed and res.complet:
        gabarit_version = read_version(gabarit)
        try:
            _advance_pin(res, app_root, gabarit, gabarit_version, backup)
        except EcritureRefusee as exc:
            res.pin_avance = False
            res.note(f"⚠ pin non avancé — {exc}")
    if backup.exists():
        res.backup_dir = backup
    return res


def _apply_merges(res: ApplyResult, app_root: Path, gabarit: Path, entries: list[dict], rules: dict,
                  base_commit: str | None, backup: Path) -> None:
    """Fichiers MERGE : la stratégie de chacun (`apply_merge`) ; un conflit est nommé, rien
    n'est écrit ; un fichier fusionné est un changement."""
    for entry in entries:
        rel = entry["path"]
        if entry.get("class") != MERGE or entry.get("managed_by") or rel not in rules or _protected(rel):
            continue
        why = _escape_reason(app_root, rel)
        if why:
            res.refuses.append(rel)
            res.note(f"⛔ refusé : {rel} — {why}")
            continue
        try:
            issue = apply_merge(app_root, gabarit, rel, rules[rel], backup, base_commit)
        except (ValueError, TypeError, AttributeError) as exc:   # JSON invalide, stratégie inconnue…
            res.merge_conflits.append(rel)
            res.note(f"❌ fusion impossible : {rel} — {exc}")
            continue
        if issue == FUSIONNE:
            res.merge_fusionnes.append(rel)
            res.changed = True
            res.note(f"🔀 fusionné ({rules[rel].get('strategy')}) : {rel}")
        elif issue == CONFLIT:
            res.merge_conflits.append(rel)
            res.note(f"❌ conflit de fusion : {rel} — clé redéfinie par l'app et changée par le "
                     f"gabarit depuis le pin ; rien n'est écrit, la clé est nommée ci-dessus")


def _apply_lock(res: ApplyResult, app_root: Path, entries: list[dict], backup: Path) -> None:
    """GENERATED_SYNC : le lockfile est régénéré par npm quand il le doit (`regenerate_lock`) —
    jamais copié, jamais fusionné. L'ancien est sauvegardé, le diff écrit après coup."""
    if not any(e["path"] == LOCK_PATH and e.get("class") == GENERATED_SYNC and not e.get("managed_by")
               for e in entries):
        return
    if (why := _escape_reason(app_root, LOCK_PATH)) is not None:   # écrit par npm, hors primitive
        res.refuses.append(LOCK_PATH)
        res.note(f"⛔ refusé : {LOCK_PATH} — {why} ; npm n'est pas lancé")
        return
    if lock_state(app_root) == SANS_FRONTEND:                    # app sans frontend : rien à régénérer
        return
    lock_path = app_root / LOCK_PATH
    forced = PACKAGE_JSON in res.merge_fusionnes
    if not forced and lock_state(app_root) == A_JOUR:
        res.lock = DEJA_A_JOUR
    else:
        attempted = (app_root / SOCLE_PACKAGE).is_file()          # sans lien socle, npm n'est pas lancé : rien à sauvegarder
        saved = _save_original(lock_path, backup, LOCK_PATH) if attempted and lock_path.is_file() else None
        res.lock = regenerate_lock(app_root, force=forced)
        if saved is not None and lock_path.is_file():
            _write_diff(saved, lock_path.read_bytes(), LOCK_PATH)
    res.lock_message = lock_message(app_root, res.lock)
    if res.lock == REGENERE:
        res.changed = True
        res.rappels.insert(res.rappels.index("make lint") + 1, RAPPEL_LOCK)
        res.note(f"🔒 lockfile : régénéré par npm install — {LOCK_PATH}")
    elif res.lock == IMPOSSIBLE:
        res.note(f"❌ lockfile : impossible à régénérer — {res.lock_message}")


def _apply_hub_app_keys(res: ApplyResult, app_root: Path, gabarit: Path, entries: list[dict], backup: Path) -> None:
    """GENERATED_ONCE : jamais réécrit — seul `hub-app.yaml` reçoit les clés de premier niveau
    nouvelles du gabarit (`apply_new_keys`), quand l'app et le gabarit le portent tous deux."""
    if not any(e["path"] == HUB_APP and e.get("class") == GENERATED_ONCE for e in entries):
        return
    if not (app_root / HUB_APP).is_file() or not (gabarit / HUB_APP).is_file():
        return
    if (why := _escape_reason(app_root, HUB_APP)) is not None:
        res.refuses.append(HUB_APP)
        res.note(f"⛔ refusé : {HUB_APP} — {why}")
        return
    errors = (OSError, ValueError, TypeError, AttributeError) + ((yaml.YAMLError,) if yaml is not None else ())
    try:
        added = apply_new_keys(app_root, gabarit, HUB_APP, backup)
    except errors as exc:
        res.note(f"❌ {HUB_APP} : clés nouvelles non appliquées — {exc}")
        return
    res.cles_ajoutees = added
    if added:
        res.changed = True
        res.note(f"✅ clés nouvelles du gabarit ajoutées à {HUB_APP} : {', '.join(added)}")


def advance_pin(app_root: Path, version: str, backup_dir: Path | None = None) -> bool:
    """Remplace la valeur de `APP_TEMPLATE_VERSION` dans `.env.example` — et seulement là :
    `.env` n'est jamais écrit, `make update-env` le reporte. False si la clé est absente ou
    déjà à `version` ; l'ancien fichier est sauvegardé quand `backup_dir` est donné."""
    path = Path(app_root) / ENV_EXAMPLE
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    new, count = _RE_PIN.subn(f"{ENV_PIN_KEY}={version}", text)
    if not count or new == text:
        return False
    if backup_dir is not None:
        _backup_and_write(path, backup_dir, ENV_EXAMPLE, new)
    else:
        _write_file(path, new)
    return True


def _advance_pin(res: ApplyResult, app_root: Path, gabarit: Path, version: str, backup: Path) -> None:
    """Le pin avance à `version` : l'app porte désormais le manifeste du gabarit (sa copie est
    le pin : version d'origine de chaque COPY, base des prochaines fusions) et `.env.example`
    dit la version — `.env`, jamais."""
    manifest_path = app_root / MANIFEST_NAME
    gab_text = (gabarit / MANIFEST_NAME).read_text(encoding="utf-8")
    if _read_bytes(manifest_path) != gab_text.encode("utf-8"):
        _backup_and_write(manifest_path, backup, MANIFEST_NAME, gab_text)
        res.pin_ecrits.append(MANIFEST_NAME)
    if advance_pin(app_root, version, backup):
        res.pin_ecrits.append(ENV_EXAMPLE)
    res.pin_avance = True
    if res.pin_ecrits:
        res.note(f"📌 pin : {res.pin or 'aucun'} → {version} ({', '.join(res.pin_ecrits)}) — "
                 f".env via make update-env, jamais ici")


def format_apply_result(res: ApplyResult) -> str:
    """Sortie humaine de `--apply` : le journal (une ligne par fichier), la sauvegarde, les
    rappels de vérification, le bilan — jamais « à niveau » tant qu'une fusion conserve une
    spécificité, qu'un fichier reste à trancher ou que le manifeste est invalide."""
    if res.est_gabarit:
        return f"✅ {GABARIT_MESSAGE}"
    lines = list(res.journal)
    if res.backup_dir is not None:
        lines.append(f"💾 sauvegarde des fichiers remplacés (copie + diff) : {BACKUP_ROOT}/{res.backup_dir.name}/")
    lines.append("Rappels — " + " ; ".join(res.rappels))
    if res.manifest_invalide:
        lines.append(f"❌ manifeste invalide — rien n'est écrit : {' ; '.join(res.manifest_invalide)}")
    unchanged = res.a_trancher_inchanges
    if unchanged:
        lines.append(f"❌ {len(unchanged)} fichier(s) à trancher (conflit ou refus) — ces fichiers sont inchangés")
    if res.fusionnes:
        lines.append(f"❌ {len(res.fusionnes)} fusion(s) conservent une spécificité de l'app "
                     f"({', '.join(res.fusionnes)}) : la déplacer ({APP_MK}, {OVERRIDE}, hooks Docker, .env) "
                     f"puis relancer — ou --accept <chemin> pour reprendre la version du gabarit")
    elif not unchanged and res.lock == IMPOSSIBLE:
        lines.append(f"❌ lockfile non régénéré — l'app n'est pas à niveau : {res.lock_message}")
    elif res.changed and res.complet:
        lines.append("✅ Tout est appliqué — l'app est à niveau du gabarit")
    elif not res.changed and not unchanged and not res.manifest_invalide:
        lines.append("✅ Rien à changer — l'app est à niveau du gabarit")
    if res.retires:
        lines.append(f"🗑 {len(res.retires)} fichier(s) gabarit-seulement retiré(s) de l'app — copiés sous "
                     f"{BACKUP_ROOT}/{res.backup_dir.name if res.backup_dir else '<horodatage>'}/{RETIRES_DIR}/")
    for rel in res.accepts_inconnus:
        lines.append(f"⚠ --accept {rel} : rien à écraser sous ce chemin (inconnu du manifeste, ou copie non "
                     f"refusée et non en conflit) — option ignorée")
    return "\n".join(lines)


def _run_apply(app_root: Path, args: argparse.Namespace) -> int:
    res = apply_all(app_root, env=os.environ, accepted=set(args.accept), accept_all=args.accept_all)
    print(format_apply_result(res))
    if not res.complet:
        return 1
    if res.accepts_inconnus and not res.changed:            # rien d'autre à faire : l'option ignorée se voit
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée des cibles `sync-template` / `sync-template-apply`.

    `--check` (défaut) : lecture seule, exit 0 si l'app est à niveau, 1 sinon ; `--json`
    pour la sortie machine. `--apply` : mise à niveau, exit 0 si tout est appliqué ET que
    l'app est à niveau, 1 s'il reste une fusion conservant une spécificité, un conflit, un
    refus, un manifeste invalide, un lockfile impossible à régénérer — ou un `--accept` ignoré
    quand rien d'autre n'était à faire. Depuis le gabarit lui-même : « c'est le gabarit —
    rien à synchroniser », exit 0. Gabarit introuvable, checkout du gabarit incohérent avec
    le pin, écriture refusée (lien symbolique) : message sur stderr, exit 2 (ce n'est pas un
    état de l'app), rien écrit."""
    parser = argparse.ArgumentParser(
        prog="sync_template.py",
        description="État (`--check`, lecture seule) et mise à niveau (`--apply`) d'une app "
                    "face au gabarit HUBapp_TEMPLATE_base.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true", help="état de l'app face au gabarit, lecture seule (défaut)")
    action.add_argument("--apply", action="store_true",
                        help="mettre l'app à niveau : sauvegarde sous .sync-template/, aucun commit, jamais .env")
    parser.add_argument("--json", action="store_true", help="--check : rapport machine (JSON) sur stdout")
    parser.add_argument("--app-dir", default=".", metavar="CHEMIN", help="racine de l'app (défaut : le dossier courant)")
    parser.add_argument("--accept", action="append", default=[], metavar="CHEMIN",
                        help="--apply : écrase cette copie refusée (ou en conflit) par celle du gabarit, "
                             "avec sauvegarde (répétable)")
    parser.add_argument("--accept-all", action="store_true",
                        help="--apply : écrase toutes les copies refusées (sans base), avec sauvegarde")
    args = parser.parse_args(argv)
    app_root = Path(args.app_dir).resolve()
    try:
        if is_gabarit_root(app_root):
            if args.json and not args.apply:
                print(json.dumps({"est_gabarit": True, "a_niveau": True, "message": GABARIT_MESSAGE}, ensure_ascii=False))
            else:
                print(f"✅ {GABARIT_MESSAGE}")
            return 0
        if args.apply:
            return _run_apply(app_root, args)
        if args.accept or args.accept_all:
            print("⚠ --accept / --accept-all sont des options de --apply : ignorées par --check", file=sys.stderr)
        report = build_report(app_root, env=os.environ)
        if args.json:
            print(json.dumps(report_to_json(report), ensure_ascii=False, indent=2))
        else:
            print(format_report(report))
        return 0 if report.a_niveau else 1
    except (GabaritIntrouvable, CheckoutIncoherent, EcritureRefusee) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
