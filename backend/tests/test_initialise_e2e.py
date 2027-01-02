"""E2E INITIALISE — filet de régression du scaffolding complet (repo-only).

Valide l'état COMMITTÉ du template : export `git archive HEAD` dans un tmp,
exécution réelle du scaffold, assertions sur le résultat (exit 0, aucune
étape « Fichier non trouvé », certificat à l'identité demandée, identité
portée par `.env`, outillage livré byte-identique au gabarit, scripts
d'action générés, self-destruct, démo absente/présente selon le mode).

C'est le filet qui manquait : INITIALISE a pourri silencieusement pendant
18 jours (2.35.0 → 2.37.0) après la restructuration app fine, faute de
couverture E2E — les tests unitaires ne couvraient que des fonctions isolées.

Zéro identité dans les copies (gabarit R2) : l'identité d'une app vit dans
`.env` (APP_SLUG, APP_NAME, APP_KIND), `hub-app.yaml` et `frontend/package.json`.
Les assertions « byte-identique » portent sur l'état committé : une modification
d'INITIALISE.py non commitée y est rouge jusqu'au commit — attendu.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

_HERE = Path(__file__).resolve().parent
REPO = _HERE.parents[1]

pytestmark = pytest.mark.skipif(
    not (REPO / "scripts" / "build_manifest.py").is_file()
    or shutil.which("git") is None,
    reason="scripts/build_manifest.py (gabarit seulement) ou git absent — test repo-only",
)


def _export_template(tmp: Path) -> None:
    """Exporte l'état committé (HEAD) du template dans tmp."""
    archive = subprocess.run(
        ["git", "archive", "HEAD"], cwd=REPO, check=True,
        capture_output=True, timeout=60,
    )
    subprocess.run(["tar", "-x", "-C", str(tmp)], input=archive.stdout,
                   check=True, timeout=60)


def _scaffold(tmp: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "INITIALISE.py", "Exemple App", "--yes", *extra],
        cwd=tmp,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _head_tree(*paths: str) -> dict[str, bytes]:
    """Fichiers committés (HEAD) sous les chemins donnés — {chemin: octets}, sans écrire sur disque."""
    archive = subprocess.run(
        ["git", "archive", "HEAD", *paths], cwd=REPO, check=True,
        capture_output=True, timeout=60,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}


def _env_values(env_path: Path) -> dict[str, str]:
    """Clés = valeurs d'un `.env` généré (lignes de commentaire et vides ignorées)."""
    values = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key and not key.startswith("#"):
            values[key] = value
    return values


def test_scaffold_auto_clean_exit0(tmp_path):
    """Mode auto (clean par défaut) : scaffold complet sans erreur."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp)
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Fichier non trouvé" not in r.stdout, "une étape a ciblé un fichier absent"
    assert "avertissements" not in r.stdout
    # Scripts d'action générés + self-destruct effectué
    assert (tmp / "ACTIONS" / "LINUX" / "START.sh").is_file()
    assert not (tmp / "INITIALISE.py").exists()
    # Certificat substitué + identité mode auto (kind=business : certificat business)
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "exemple-app"
    assert data["metadata"]["name"] == "Exemple App"
    assert data["spec"]["type"] == "business"
    # Zéro identité dans les copies : l'identité vit dans .env, pas dans backend/tests.
    # Le type attendu par les tests générés (conftest : APP_KIND de l'env) = type du certificat.
    env = _env_values(tmp / ".env")
    assert env["APP_SLUG"] == "exemple-app" and env["APP_NAME"] == "Exemple App"
    assert env["APP_KIND"] == data["spec"]["type"] == "business"
    # Pin du gabarit : APP_TEMPLATE_VERSION = VERSION du gabarit au moment de la génération
    # (dans .env et .env.example) ; il ne suivra jamais VERSION de l'app (0.0.1).
    head_version = _head_tree("VERSION")["VERSION"].decode("utf-8").strip()
    assert env["APP_TEMPLATE_VERSION"] == head_version and env["APP_VERSION"] == "0.0.1"
    env_example = (tmp / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^APP_TEMPLATE_VERSION=(.+)$", env_example, re.MULTILINE).group(1).strip() == head_version
    conftest = (tmp / "backend" / "tests" / "conftest.py").read_bytes()
    assert conftest == _head_tree("backend/tests/conftest.py")["backend/tests/conftest.py"], (
        "backend/tests/conftest.py : identité cuite (le conftest est livré tel quel)"
    )
    # Libellés du kind business (LICENSE.md, README.md)
    assert "Application métier" in (tmp / "LICENSE.md").read_text(encoding="utf-8")
    assert "Initialisée comme application métier" in (tmp / "README.md").read_text(
        encoding="utf-8"
    )
    # Message final : plus d'URL à port vide (les ports arrivent au make sync-env)
    assert "make sync-env && make up" in r.stdout
    assert "ports alloués par le Hub au" in r.stdout
    assert not re.search(r"http://localhost:(?:\D|$)", r.stdout), "URL à port vide dans le message final"
    # Démo retirée (mode clean) et router sans la route démo
    assert not (tmp / "frontend" / "src" / "components" / "ExampleList.jsx").exists()
    assert not (tmp / "frontend" / "src" / "routes" / "demo").exists()
    router_src = (tmp / "frontend" / "src" / "router.js").read_text(encoding="utf-8")
    assert "DemoFormRoute" not in router_src and "demo/form" not in router_src
    # Régression template ≥ 2.39.1 : l'ancre littérale du tableau ne matchait plus
    # depuis callbackRoute → demoFormRoute resté référencé (ReferenceError, écran blanc).
    assert "demoFormRoute" not in router_src
    assert "callbackRoute" in router_src
    index_jsx = (tmp / "frontend" / "src" / "routes" / "index.jsx").read_text(
        encoding="utf-8"
    )
    assert "ExampleList" not in index_jsx
    # Point d'entrée débarrassé du service de mocks (import statique sinon
    # cassé après suppression de src/mocks — régression C1 du 17/11/2026)
    main_jsx = (tmp / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
    assert "startMockService" not in main_jsx
    assert "mocks" not in main_jsx
    assert "bootstrap" not in main_jsx
    # Résidus MSW retirés (worker public + dep package.json)
    assert not (tmp / "frontend" / "public" / "mockServiceWorker.js").exists()
    pkg = json.loads((tmp / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert "msw" not in pkg.get("dependencies", {})
    assert "msw" not in pkg.get("devDependencies", {})
    assert "msw" not in pkg


# --- Zéro identité dans les copies : l'outillage livré est byte-identique au gabarit ---

# Outillage que INITIALISE livrait jadis « personnalisé » (slug, nom, ports substitués).
# Il ne porte plus que des défauts neutres : l'identité est lue dans `.env` à l'exécution.
_OUTILLAGE_LIVRE = ("docker-compose.yml", "Dockerfile.frontend", "frontend/index.html")


def test_generated_outillage_is_byte_identical_to_gabarit(tmp_path):
    """`docker-compose.yml`, `Dockerfile.frontend`, `frontend/index.html` et `backend/tests/**`
    de l'app générée sont identiques au gabarit committé (classe COPY du manifeste).

    Les tests démo retirés en mode clean ne sont pas comparés : absents, jamais réécrits.
    """
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp)
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    reference = _head_tree(*_OUTILLAGE_LIVRE, "backend/tests")
    for rel in _OUTILLAGE_LIVRE:
        assert (tmp / rel).is_file(), f"{rel} absent de l'app générée"
    candidates = [tmp / rel for rel in _OUTILLAGE_LIVRE]
    candidates += sorted((tmp / "backend" / "tests").rglob("*.py"))
    assert len(candidates) > len(_OUTILLAGE_LIVRE), "backend/tests vide dans l'app générée"
    cooked = [
        p.relative_to(tmp).as_posix()
        for p in candidates
        if p.read_bytes() != reference.get(p.relative_to(tmp).as_posix())
    ]
    assert not cooked, f"identité cuite dans l'outillage livré : {cooked}"


def test_generated_app_keeps_every_delivered_backend_test(tmp_path):
    """Réciproque de la garde byte-identique : tout `backend/tests/*.py` livré (classe ≠
    GABARIT_ONLY au manifeste committé) est présent dans l'app générée en mode --demo
    (le nettoyage n'y retire aucun test).

    `_apply_manifest` retire de l'app tout ce qui est hors manifeste : un manifeste
    périmé ferait disparaître des gardes livrées aux apps sans que rien ne devienne
    rouge. `make manifest-check` le signale pour les fichiers suivis ; ce test l'empêche
    de passer inaperçu dans l'app générée.
    """
    head = _head_tree("backend/tests", "template-manifest.yaml")
    if "template-manifest.yaml" not in head:
        pytest.skip("template-manifest.yaml absent de HEAD (gabarit < 2.48)")
    doc = yaml.safe_load(head["template-manifest.yaml"].decode("utf-8"))
    gabarit_only = {f["path"] for f in doc["files"] if f["class"] == "GABARIT_ONLY"}
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--demo")
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    delivered = {p for p in head if p.startswith("backend/tests/") and p.endswith(".py")} - gabarit_only
    generated = {p.relative_to(tmp).as_posix() for p in (tmp / "backend" / "tests").rglob("*.py")}
    lost = sorted(delivered - generated)
    assert not lost, (
        f"tests livrés absents de l'app générée — manifeste périmé ? (`make manifest`) : {lost}"
    )


def test_scaffold_tool_flag(tmp_path):
    """`--tool` (opt-in) : certificat `spec.type: tool` ; `backend/tests` reste byte-identique au
    gabarit — le type attendu par les tests générés vient de `APP_KIND` (`.env`)."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--tool")
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Fichier non trouvé" not in r.stdout
    assert "avertissements" not in r.stdout
    assert not (tmp / "INITIALISE.py").exists()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["spec"]["type"] == "tool"
    assert _env_values(tmp / ".env")["APP_KIND"] == "tool"
    generated_certif = (tmp / "backend" / "tests" / "test_hub_app_yaml.py").read_bytes()
    assert generated_certif == _head_tree("backend/tests/test_hub_app_yaml.py")[
        "backend/tests/test_hub_app_yaml.py"
    ], "test_hub_app_yaml.py : type attendu cuit dans les tests livrés"


def test_scaffold_rejects_invalid_forced_slug(tmp_path):
    """`--force-slug` hors contrat Hub : refus sur stdout (exit 1), rien écrit, script conservé."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--force-slug", "Bad_Slug")
    assert r.returncode == 1, f"slug invalide avalé:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Le slug forcé est invalide" in r.stdout
    assert "avertissements" not in r.stdout
    assert "✅ Initialisation terminée" not in r.stdout
    assert "Traceback" not in r.stderr
    assert not (tmp / ".env").exists()
    assert (tmp / "INITIALISE.py").is_file()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "mon-app"


def test_scaffold_rejects_app_name_with_forbidden_character(tmp_path):
    """Nom avec guillemet double (mode auto) : refus sur stdout, exit 1, rien écrit.

    Sinon le nom est injecté tel quel dans le source Python des tests générés :
    `make test` en SyntaxError dans l'app obtenue, alors que le scaffold dit « succès ».
    """
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = subprocess.run(
        [sys.executable, "INITIALISE.py", 'Mon "App"', "--yes"],
        cwd=tmp, capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 1, f"nom accepté:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "nom de l'application" in r.stdout
    assert "avertissements" not in r.stdout
    assert "✅ Initialisation terminée" not in r.stdout
    assert "Traceback" not in r.stderr
    assert not (tmp / ".env").exists()
    assert (tmp / "INITIALISE.py").is_file()


# --- Identité identique aux défauts du gabarit (slug mon-app) : substitutions sans effet ---

# Fiche « identique aux défauts » du gabarit : slug, nom, description, Hub et ports
# de docker-compose/Dockerfile.frontend sont ceux du template → rien à remplacer.
_DEFAULTS_PROFILE = {
    "format_version": "1.0",
    "app": {"slug": "mon-app", "name": "Mon Application",
            "description": "Template d'application avec authentification Hub"},
    "client": {"name": "POULIDOR Test"},
    "license": {"quote_number": "TEST-2026-0001", "quote_date": "2026-12-03"},
    "hub": {"host": "192.0.2.11", "api_port": 8000, "frontend_port": 80},
    "ports": {"api": 9045, "frontend": 4250},
    "options": {"clean_demo": True},
}


def test_scaffold_accepts_template_default_identity(tmp_path):
    """Slug `mon-app` + nom « Mon Application » (défauts du gabarit, exemple des docs) : exit 0.

    Régression (revue de branche) : substitutions identiques → « Aucun motif trouvé »
    dans Dockerfile.frontend → avertissements, exit 1, pas d'auto-suppression.
    """
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = subprocess.run(
        [sys.executable, "INITIALISE.py", "Mon Application", "--yes", "--force-slug", "mon-app"],
        cwd=tmp, capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Aucun motif trouvé" not in r.stdout
    assert "avertissements" not in r.stdout
    assert not (tmp / "INITIALISE.py").exists()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "mon-app"
    assert data["metadata"]["name"] == "Mon Application"


def test_scaffold_profile_identical_to_template_defaults(tmp_path):
    """Fiche client identique aux défauts du gabarit : exit 0, certificat slug `mon-app`."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    (tmp / "profile.json").write_text(json.dumps(_DEFAULTS_PROFILE), encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "INITIALISE.py", "--profile", "profile.json", "--yes"],
        cwd=tmp, capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Aucun motif trouvé" not in r.stdout
    assert "avertissements" not in r.stdout
    assert not (tmp / "INITIALISE.py").exists()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "mon-app"
    assert data["metadata"]["name"] == "Mon Application"


def test_scaffold_demo_keeps_demo_content(tmp_path):
    """Mode --demo : scaffold OK, contenu de démonstration conservé."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--demo")
    assert r.returncode == 0, f"scaffold KO:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Fichier non trouvé" not in r.stdout
    assert (tmp / "frontend" / "src" / "components" / "ExampleList.jsx").exists()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "exemple-app"


# --- Liste blanche stricte : aucune option inconnue avalée en silence ---

# Fiche client minimale valide (champs requis par load_client_profile).
# Valeurs volontairement ≠ défauts du template (slug mon-app, port 9045) :
# update_file() signale « Aucun motif trouvé » si les substitutions sont des identités.
_MINIMAL_PROFILE = {
    "format_version": "1.0",
    "app": {"slug": "profil-app", "name": "App Profil", "description": "App de test"},
    "client": {"name": "POULIDOR Test"},
    "license": {"quote_number": "TEST-2026-0001", "quote_date": "2026-12-03"},
    "hub": {"host": "192.0.2.11", "api_port": 8000, "frontend_port": 80},
    "ports": {"api": 9145, "frontend": 4350},
    "options": {"clean_demo": True},
}


def test_scaffold_rejects_backend_flag(tmp_path):
    """`--backend rust` rejeté avant toute écriture : pas d'app Python pour une demande Rust."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--backend", "rust")
    assert r.returncode == 1, f"option avalée:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "--backend" in r.stdout
    assert "create_app.sh" in r.stdout
    assert "✅ Initialisation terminée" not in r.stdout
    assert (tmp / "INITIALISE.py").is_file()
    assert not (tmp / ".env").exists()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "mon-app"


def test_scaffold_profile_rejects_backend_flag(tmp_path):
    """Chemin A (profil + --yes) : `--backend rust` rejeté, rien écrit, VERSION intacte."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    (tmp / "profile.json").write_text(json.dumps(_MINIMAL_PROFILE), encoding="utf-8")
    version_before = (tmp / "VERSION").read_text(encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "INITIALISE.py", "--profile", "profile.json", "--yes",
         "--backend", "rust"],
        cwd=tmp, capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 1, f"option avalée:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "--backend" in r.stdout
    assert "create_app.sh" in r.stdout
    assert not (tmp / ".env").exists()
    assert (tmp / "VERSION").read_text(encoding="utf-8") == version_before
    assert (tmp / "INITIALISE.py").is_file()


def test_scaffold_rejects_unknown_option(tmp_path):
    """Option inconnue (`--tailwind`) : erreur explicite, pas de scaffold."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--tailwind")
    assert r.returncode == 1, f"option avalée:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "Option inconnue" in r.stdout


def test_scaffold_force_slug_backend_rust_rejected(tmp_path):
    """`--force-slug --backend rust` : `--backend` n'est jamais absorbé comme slug, message orienté."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = _scaffold(tmp, "--force-slug", "--backend", "rust")
    assert r.returncode == 1, f"option absorbée:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "--backend" in r.stdout
    assert "create_app.sh" in r.stdout
    assert not (tmp / ".env").exists()
    assert (tmp / "INITIALISE.py").is_file()


def test_scaffold_bare_force_slug_backend_rust_never_names_app(tmp_path):
    """Reproduction reviewer (sans nom d'app) : `--force-slug --backend rust --yes` ne doit
    jamais livrer une app « rust » (slug --backend) ni s'auto-détruire."""
    tmp = tmp_path / "app"
    tmp.mkdir()
    _export_template(tmp)
    r = subprocess.run(
        [sys.executable, "INITIALISE.py", "--force-slug", "--backend", "rust", "--yes"],
        cwd=tmp, capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 1, f"app nommée rust:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}"
    assert "--backend" in r.stdout
    assert "create_app.sh" in r.stdout
    assert not (tmp / ".env").exists()
    assert (tmp / "INITIALISE.py").is_file()
    data = yaml.safe_load((tmp / "hub-app.yaml").read_text(encoding="utf-8"))
    assert data["metadata"]["slug"] == "mon-app"
    assert data["metadata"]["name"] == "Mon Application"
