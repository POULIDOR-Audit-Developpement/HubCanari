#!/usr/bin/env python3
"""Banc E2E canary-socle — Hub de test isolé (jamais les noms/port prod).

Orchestrateur complet : boot Hub/app banc → approval → run full → rapport.
Utilise  (même dossier).

Règle absolue (piège payé, skill migrate-app-to-socle) : slug `canary-socle-banc`,
projets compose `pouly-banc` (Hub) et `canary-banc` (app), ports Hub +18000,
app banc 19100/14300 — jamais `pouly-test` ni les ports prod.
"""
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import report as report_module  # noqa: E402  # même dossier banc/

BANC_SUFFIX = "-banc"
HUB_PROJECT = "pouly-banc"
APP_PROJECT = "canary-banc"

HUB_API_PORT = "18000"
HUB_FRONTEND_PORT = "18080"
HUB_HTTPS_PORT = "18443"
APP_API_PORT = "19100"
APP_FRONT_PORT = "14300"

# Racines par défaut : scripts/banc/ -> APPS/canary-socle -> APPS -> POULIDOR
REPO_ROOT = Path(__file__).resolve().parents[2]
POULIDOR_ROOT = REPO_ROOT.parents[1]
HUB_BASE_DIR = POULIDOR_ROOT / "HUB_base"

TELEPHONIE_DIR = POULIDOR_ROOT / "APPS" / "telephonie-api"


def banc_slug(slug: str) -> str:
    """Slug dédié banc — un slug sans suffixe n'arrive JAMAIS sur le Hub de test."""
    return f"{slug}{BANC_SUFFIX}"


def hub_env() -> dict:
    """Overrides du Hub de test (pattern scripts/test_flux_complet.sh)."""
    return {
        "HUB_API_PORT": HUB_API_PORT,
        "HUB_FRONTEND_PORT": HUB_FRONTEND_PORT,
        "HUB_HTTPS_PORT": HUB_HTTPS_PORT,
        "HUB_HTTPS_ENABLED": "false",
        "APP_ENV": "development",
        "AUTO_GENERATE_KEYS": "true",
        "FORCE_REPLACE_APP": "true",
        "SKIP_PASSWORD_CHECK": "true",
        "ALLOW_PLAINTEXT_SECRETS": "true",
        "DOCKER_SYNC_INTERVAL": "0",
        "APP_WHITELIST_NETWORKS": "10.98.0.0/16,10.50.60.0/24,172.16.0.0/12",
        "APP_PORT_API_START": "19000",
        "APP_PORT_API_END": "19499",
        "APP_PORT_FRONTEND_START": "14200",
        "APP_PORT_FRONTEND_END": "14699",
        "HOST_UID": str(os.getuid()),
        # Identifiants admin du Hub DE TEST uniquement (dev + plaintext assumés)
        "ADMIN_USERNAME": "admin",
        "ADMIN_PASSWORD": "banc-admin-password",
    }


def app_env() -> dict:
    """Overrides de l'app canary en banc : slug dédié, full autorisé, pair banc."""
    return {
        "APP_SLUG": banc_slug("canary-socle"),
        "HUB_HOST": "localhost",
        "HUB_INTERNAL_HOST": "host.docker.internal",
        "HUB_API_PORT": HUB_API_PORT,
        "API_PORT": APP_API_PORT,
        "FRONTEND_PORT": APP_FRONT_PORT,
        "FRONTEND_HTTPS_PORT": str(int(APP_FRONT_PORT) + 1),
        "APP_SUBNET": "10.50.60.0/24",
        # cert_sync est no-op si HTTPS_ENABLED=false (socle) — le banc doit
        # faire émettre les certs PKI réelles au boot (post-restart post-approval).
        "HTTPS_ENABLED": "true",
        # App M2M partagée : visible dans la découverte (checks m2m_discovery/outbox)
        "IS_SHARED": "true",
        "VALIDATION_ALLOW_FULL": "true",
        "M2M_PEER_SLUG": banc_slug("telephonie"),
        "NOTIF_TEST_USER": "banc-test",
    }


def _merge_env(example_path: Path, overrides: dict, out_path: Path) -> Path:
    """Écrit <out> = .env.example avec les clés d'overrides écrasées à la fin."""
    lines = []
    if example_path.exists():
        override_keys = set(overrides)
        for line in example_path.read_text().splitlines():
            key = line.split("=", 1)[0].strip()
            if key and key not in override_keys:
                lines.append(line)
    lines.extend(f"{k}={v}" for k, v in overrides.items())
    out_path.write_text("\n".join(lines) + "\n")
    return out_path


def write_hub_env(hub_base: Path = HUB_BASE_DIR) -> Path:
    from cryptography.fernet import Fernet
    overrides = hub_env()
    # Clés éphémères (dev/test uniquement — générées à chaque banc)
    overrides["HUB_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    overrides["SECRETS_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    return _merge_env(hub_base / ".env.example", overrides,
                      hub_base / ".env.banc")


def write_app_env(app_dir: Path) -> Path:
    return _merge_env(app_dir / ".env.example", app_env(), app_dir / ".env.banc")


def _run(cmd: list, cwd: Path = None, capture: bool = False) -> int:
    print(f"$ {' '.join(str(c) for c in cmd)}" + (f"  (cwd={cwd})" if cwd else ""))
    result = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                            check=False,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.STDOUT if capture else None)
    if capture and result.stdout:
        print(result.stdout.decode(errors="replace"))
    return result.returncode


HUB_COMPOSE_FILES = ["docker-compose.yml", "docker-compose.test.yml",
                     str(Path(__file__).resolve().parent / "docker-compose.banc.yml")]


def _hub_compose_cmd(*args: str) -> list:
    cmd = ["docker", "compose", "-p", HUB_PROJECT]
    for f in HUB_COMPOSE_FILES:
        cmd += ["-f", str(f)]
    return cmd + ["--env-file", ".env.banc", *args]


def boot_hub(hub_base: Path = HUB_BASE_DIR, capture: bool = False) -> None:
    write_hub_env(hub_base)
    _run(_hub_compose_cmd("up", "-d", "--build"), cwd=hub_base, capture=capture)


def boot_app(app_dir: Path = REPO_ROOT, capture: bool = False) -> None:
    write_app_env(app_dir)
    _run(["docker", "compose", "-p", APP_PROJECT,
          "--env-file", ".env.banc", "up", "-d", "--build"],
         cwd=app_dir, capture=capture)


def teardown(hub_base: Path = HUB_BASE_DIR, app_dir: Path = REPO_ROOT,
             keep: bool = False, capture: bool = False) -> None:
    if keep:
        print("🔒 --keep : stacks laissées en l'état (pouly-banc / canary-banc)")
        return
    if (app_dir / ".env.banc").exists():
        _run(["docker", "compose", "-p", APP_PROJECT, "--env-file", ".env.banc",
              "down", "-v"], cwd=app_dir, capture=capture)
    if (hub_base / ".env.banc").exists():
        _run(_hub_compose_cmd("down", "-v"), cwd=hub_base, capture=capture)


def wait_health(url: str, timeout_s: int = 180) -> bool:
    """Sonde /health jusqu'à 200 (ou timeout)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(3)
    return False


# =============================================================================
# Orchestration E2E (Task 9)
# =============================================================================

import json  # noqa: E402
from urllib.request import Request  # noqa: E402
from urllib.error import HTTPError, URLError  # noqa: E402

HUB_URL = f"http://localhost:{HUB_API_PORT}"
APP_URL = f"http://localhost:{APP_API_PORT}"
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "banc-admin-password"
BANC_TEST_USER = "banc-test"
BANC_TEST_PASSWORD = "banc-test-password"
REPORT_DIR = Path("/tmp/opencode/banc_canary")


def _http(method: str, url: str, token: str = None, json_body: dict = None,
          form: dict = None, timeout: int = 30):
    """http verbosité minimale via urllib (zéro dépendance)."""
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if form is not None:
        from urllib.parse import urlencode
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode(errors="replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body
    except HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, body


def login_admin() -> str:
    status, body = _http("POST", f"{HUB_URL}/api/auth/token",
                         form={"grant_type": "password",
                               "username": ADMIN_USERNAME,
                               "password": ADMIN_PASSWORD})
    if status != 200 or not body.get("access_token"):
        raise RuntimeError(f"login admin échoué ({status}): {str(body)[:200]}")
    return body["access_token"]


def ensure_user(token: str, username: str, password: str) -> None:
    status, body = _http("POST", f"{HUB_URL}/api/users/", token=token,
                         json_body={"username": username, "password": password,
                                    "is_admin": False})
    if status in (201, 200):
        print(f"👤 utilisateur {username} créé")
    elif status == 409 or "already" in str(body).lower():
        print(f"👤 utilisateur {username} déjà présent")
    else:
        print(f"⚠️ création utilisateur {username}: {status} {str(body)[:150]}")


def approve_app(token: str, slug: str) -> int:
    """Approuve l'app et retourne son id Hub (pour l'assignation de rôle)."""
    status, body = _http("POST", f"{HUB_URL}/api/apps/{slug}/approve", token=token,
                         json_body={"approve": True})
    print(f"{'✅' if status == 200 else '⚠️'} approve {slug}: {status} {str(body)[:120]}")
    app = body.get("application", {}) if isinstance(body, dict) else {}
    return app.get("id")


def assign_admin_role(token: str, slug: str, app_id: int, user_id: int = 1) -> None:
    """Assigne l'app (rôle admin) à l'utilisateur admin — sinon le JWT n'a pas
    l'app dans son claim `apps` et require_role('admin') refuse (« Actuel: aucun »)."""
    if not app_id:
        print(f"⚠️ assignation: pas d'id Hub pour {slug}")
        return
    # Retry : l'approve peut committer avec un léger délai (404 flaky observé).
    for attempt in range(1, 4):
        status, body = _http("POST", f"{HUB_URL}/api/users/{user_id}/apps", token=token,
                             json_body={"assignments": [{"app_id": app_id, "role": "admin"}]})
        if status in (200, 201):
            break
        print(f"⚠️ assignation tentative {attempt}/3: {status} {str(body)[:120]}")
        time.sleep(2)
    print(f"{'✅' if status in (200, 201) else '⚠️'} assignation admin/{slug}: "
          f"{status} {str(body)[:120]}")


def create_oidc_client(token: str, slug: str) -> None:
    """Crée le client OIDC de l'app banc — le check sso_flow (full) teste alors
    un client CONNU (302 réel) au lieu d'un 404 métier « client inconnu »."""
    status, body = _http("POST", f"{HUB_URL}/api/oidc/clients", token=token,
                         json_body={"name": slug, "client_id": slug,
                                    "redirect_uris": [f"{APP_URL}/callback",
                                                      "http://localhost:14300/callback"],
                                    "auto_approve": True})
    if status in (201, 200):
        print(f"✅ client OIDC créé pour {slug}")
    elif status in (400, 409):
        print(f"👤 client OIDC {slug} déjà présent")
    else:
        print(f"⚠️ création client OIDC: {status} {str(body)[:150]}")


def run_validation(admin_token: str, timeout_s: int = 240):
    status, body = _http("POST", f"{APP_URL}/api/validation/run?profile=full",
                         token=admin_token, json_body={}, timeout=timeout_s)
    return status, body


def docker_exec_parity(container: str) -> str:
    result = subprocess.run(
        ["docker", "exec", container, "python", "-c", "import hub_socle; print(hub_socle.__version__)"],
        capture_output=True, text=True, check=False)
    return result.stdout.strip() or f"ERREUR: {result.stderr.strip()[:120]}"


def hub_app_depends(token: str, slug: str) -> str:
    status, graph = _http("GET", f"{HUB_URL}/api/apps/dependencies", token=token)
    if status != 200:
        return f"graphe de dépendances indisponible ({status})"
    text = json.dumps(graph)
    return (f"slug {slug} présent dans le graphe de dépendances"
            if slug in text else f"{slug} ABSENT du graphe de dépendances")


def run_full_banc(keep: bool = False, skip_hub_boot: bool = False) -> int:
    print("=== Banc canary-socle — Hub de test isolé (pouly-banc / canary-banc) ===")
    extras: list[tuple[str, str]] = []
    try:
        if not skip_hub_boot:
            boot_hub(capture=True)
        ok = wait_health(f"{HUB_URL}/health")
        if not ok:
            print("❌ Hub de test non healthy (180s)")
            return 1
        print(f"✅ Hub healthy sur {HUB_URL}")

        admin_token = login_admin()
        print("✅ login admin")
        ensure_user(admin_token, BANC_TEST_USER, BANC_TEST_PASSWORD)

        boot_app(capture=True)
        if not wait_health(f"{APP_URL}/api/health"):
            print("❌ app banc non healthy (180s)")
            return 1
        print(f"✅ app banc healthy sur {APP_URL}")

        app_id = approve_app(admin_token, banc_slug("canary-socle"))
        assign_admin_role(admin_token, banc_slug("canary-socle"), app_id)
        # Token REEMIS : le claim `apps` est figé à l'émission, il doit
        # inclure l'app banc pour que require_role('admin') passe.
        admin_token = login_admin()
        time.sleep(8)  # le reconnect loop de l'app récupère le SA activé
        # cert_sync : le tick de boot a tourné AVANT l'approval (SA inactif) —
        # on redémarre l'api pour que l'émission PKI se fasse avec le SA actif.
        _run(["docker", "compose", "-p", APP_PROJECT, "--env-file", ".env.banc",
              "restart", "api"], cwd=REPO_ROOT, capture=True)
        if not wait_health(f"{APP_URL}/api/health", timeout_s=180):
            print("❌ app banc non healthy après restart")
            return 1
        time.sleep(10)  # tick cert_sync du boot + register stable
        create_oidc_client(admin_token, banc_slug("canary-socle"))

        print("▶️  POST /api/validation/run?profile=full …")
        status, report = run_validation(admin_token)
        if status != 200:
            print(f"❌ run validation: HTTP {status} {str(report)[:300]}")
            return 1

        # Extras banc : parité du paquet DANS l'image (ASSERTÉE, I1 review) + depends côté Hub
        parity = docker_exec_parity(f"{banc_slug('canary-socle')}-api")
        expected_socle = _env_banc_value(REPO_ROOT / ".env.banc", "APP_SOCLE_VERSION")
        verdict = report_module.check_parity(parity, expected_socle)
        extras.append((("✅" if verdict.ok else "❌") + " parité paquet dans l'image",
                       verdict.message))
        if not verdict.ok:
            print(f"❌ parité image↔env divergente : {verdict.message}")
            return 1
        extras.append(("depends.yaml côté Hub",
                       hub_app_depends(admin_token, banc_slug("canary-socle"))))

        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        (REPORT_DIR / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
        markdown = report_module.render_markdown(report, extras=extras)
        print(markdown)
        print(f"📄 rapport JSON : {REPORT_DIR / 'report.json'}")
        return report_module.exit_code(report)
    finally:
        teardown(keep=keep)


def main(argv: list) -> int:
    keep = "--keep" in argv
    skip_hub = "--skip-hub-boot" in argv
    return run_full_banc(keep=keep, skip_hub_boot=skip_hub)




def _env_banc_value(env_path: Path, key: str) -> str:
    for line in env_path.read_text().splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
