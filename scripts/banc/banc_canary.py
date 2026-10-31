#!/usr/bin/env python3
"""Banc E2E canary-socle — Hub de test isolé (jamais les noms/port prod).

Orchestrateur complet : boot Hub/app banc → approval → run full → rapport.
Utilise  (même dossier).

Règle absolue (piège payé, skill migrate-app-to-socle) : slug `canary-socle-banc`,
projets compose `pouly-banc` (Hub) et `canary-banc` (app), ports Hub +18000,
app banc 19100/14300 — jamais `pouly-test` ni les ports prod.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import report as report_module  # noqa: E402  # même dossier banc
from scenarios.m2m_cross import run_cross_checks  # noqa: E402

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


def _lan_ip() -> str:
    """IP LAN de l'hôte : les apps banc s'annoncent avec, pour que les
    conteneurs se joignent via les ports publiés (custom_host=localhost
    serait injoignable container→container)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    finally:
        s.close()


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
        "APP_HOST": _lan_ip(),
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
        "VALIDATION_OIDC_CLIENT_SECRET": _oidc_client_secret,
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


def telephonie_env() -> dict:
    """Overrides du pair M2M banc : slug dédié, partagé (découverte), ports dédiés."""
    return {
        "APP_SLUG": banc_slug("telephonie"),
        "APP_HOST": _lan_ip(),
        "HUB_HOST": "localhost",
        "HUB_INTERNAL_HOST": "host.docker.internal",
        "HUB_API_PORT": HUB_API_PORT,
        "API_PORT": "19110",
        "FRONTEND_PORT": "14310",
        "FRONTEND_HTTPS_PORT": "14311",
        "HTTPS_ENABLED": "true",
        "APP_SUBNET": "10.50.61.0/24",
        "IS_SHARED": "true",
    }


def write_peer_env(app_dir: Path, overrides: dict) -> Path:
    return _merge_env(app_dir / ".env.example", overrides, app_dir / ".env.banc")


def boot_telephonie(app_dir: Path = TELEPHONIE_DIR, capture: bool = False) -> None:
    """Boot du pair M2M banc (app fine telephonie, branche de conversion)."""
    write_peer_env(app_dir, telephonie_env())
    _run(["docker", "compose", "-p", banc_slug("telephonie"),
          "--env-file", ".env.banc", "up", "-d", "--build"],
         cwd=app_dir, capture=capture)


def boot_app(app_dir: Path = REPO_ROOT, capture: bool = False) -> None:
    write_app_env(app_dir)
    _run(["docker", "compose", "-p", APP_PROJECT,
          "--env-file", ".env.banc", "up", "-d", "--build"],
         cwd=app_dir, capture=capture)


def teardown(hub_base: Path = HUB_BASE_DIR, app_dir: Path = REPO_ROOT,
             keep: bool = False, capture: bool = False,
             with_telephonie: bool = False) -> None:
    if keep:
        print("🔒 --keep : stacks laissées en l'état (pouly-banc / canary-banc)")
        return
    if (app_dir / ".env.banc").exists():
        _run(["docker", "compose", "-p", APP_PROJECT, "--env-file", ".env.banc",
              "down", "-v"], cwd=app_dir, capture=capture)
    if with_telephonie and (TELEPHONIE_DIR / ".env.banc").exists():
        _run(["docker", "compose", "-p", banc_slug("telephonie"),
              "--env-file", ".env.banc", "down", "-v"],
             cwd=TELEPHONIE_DIR, capture=capture)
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


_oidc_client_secret = ""


def set_oidc_secret(secret: str) -> None:
    global _oidc_client_secret
    _oidc_client_secret = secret


def create_oidc_client_with_secret(token: str, slug: str) -> str:
    """Crée (ou retrouve) le client OIDC de l'app banc et RETOURNE son secret.

    Appelé AVANT le boot de l'app : le secret voyage dans l'env du conteneur
    (VALIDATION_OIDC_CLIENT_SECRET) pour le check oidc_full.
    """
    # Readiness : sur un Hub FRAIS, la création 500 (init OIDC incomplète)
    # alors que /health répond déjà — on attend que /api/oidc/clients réponde.
    for _ in range(12):
        probe_status, _ = _http("GET", f"{HUB_URL}/api/oidc/clients", token=token)
        if probe_status == 200:
            break
        print(f"⏳ OIDC pas prêt ({probe_status}), nouvelle tentative dans 5 s…")
        time.sleep(5)

    status, body = None, None
    for attempt in range(1, 4):
        status, body = _http("POST", f"{HUB_URL}/api/oidc/clients", token=token,
                             json_body={"name": slug, "client_id": slug,
                                        "redirect_uris": [f"{APP_URL}/callback",
                                                          f"http://{_lan_ip()}:{APP_API_PORT}/callback",
                                                          "http://localhost:14300/callback"],
                                        "auto_approve": True})
        if status in (201, 200, 400, 409):
            break
        # 500 transitoire : health du Hub frais répondu avant init OIDC complète
        print(f"⚠️ création client OIDC tentative {attempt}/5: {status} "
              f"{str(body)[:120]}")
        time.sleep(5)
    if status not in (201, 200, 400, 409):
        print(f"⚠️ création client OIDC: {status} {str(body)[:150]}")
        return ""
    client_pk = (body or {}).get("id")
    # Le secret n'est exposé qu'à la (re)génération — le créer ou le régénérer.
    if status in (400, 409) or not (body or {}).get("client_secret"):
        if client_pk:
            status, body = _http(
                "POST", f"{HUB_URL}/api/oidc/clients/{client_pk}/regenerate-secret",
                token=token, json_body={})
    secret = (body or {}).get("client_secret", "")
    print(f"{'✅' if secret else '⚠️'} client OIDC {slug} (secret {'capturé' if secret else 'ABSENT'})")
    return secret


def fetch_app_id_by_slug(token: str, slug: str):
    """Id Application COURANT par slug.

    /api/apps/ (slash final obligatoire : 307 sinon) — le path /api/apps/{id}
    est ENTIER (pas de route par slug). Le Hub de test tourne avec
    FORCE_REPLACE_APP=true : chaque re-register remplace l'entrée (nouvelle
    id) → l'id doit être relu APRÈS le dernier re-register de l'app.
    """
    status, apps = _http("GET", f"{HUB_URL}/api/apps/", token=token)
    items = apps if isinstance(apps, list) else (apps or {}).get("apps", [])
    for a in items:
        if a.get("slug") == slug:
            return a.get("id")
    return None


def repush_dependencies(container: str, canary_slug: str) -> None:
    """FORCE_REPLACE_APP efface les dépendances au remplacement de l'app —
    re-push après l'approbation finale (contrat depends.yaml, trou #1)."""
    script = f"""
import asyncio
async def _m():
    from hub_socle.hub_client import hub_client
    from hub_socle.config import get_settings
    deps = hub_client._load_depends_yaml() or [{{"slug": "telephonie", "note": "banc"}}]
    tok = await hub_client.get_m2m_token()
    import httpx
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"{{get_settings().hub_api_internal_url}}/api/apps/dependencies",
                         headers={{"Authorization": f"Bearer {{tok}}",
                                   "X-Slug": "{canary_slug}"}},
                         json={{"depends_on": deps}})
        print("DEPS", r.status_code)
asyncio.run(_m())
"""
    result = subprocess.run(["docker", "exec", "-w", "/app", container,
                             "python", "-c", script],
                            capture_output=True, text=True, check=False)
    print(f"{'✅' if 'DEPS 200' in result.stdout else '⚠️'} re-push dépendances: "
          f"{(result.stdout + result.stderr).strip()[:120]}")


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


def run_full_banc(keep: bool = False, skip_hub_boot: bool = False,
                  with_telephonie: bool = False) -> int:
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

        # Client OIDC AVANT le boot de l'app : le secret voyage dans son env
        # (VALIDATION_OIDC_CLIENT_SECRET) pour le check oidc_full.
        set_oidc_secret(create_oidc_client_with_secret(
            admin_token, banc_slug("canary-socle")))

        boot_app(capture=True)
        if not wait_health(f"{APP_URL}/api/health"):
            print("❌ app banc non healthy (180s)")
            return 1
        print(f"✅ app banc healthy sur {APP_URL}")

        # cert_sync : le tick de boot a tourné AVANT l'approval (SA inactif) —
        # on redémarre l'api pour que l'émission PKI se fasse avec le SA actif.
        _run(["docker", "compose", "-p", APP_PROJECT, "--env-file", ".env.banc",
              "restart", "api"], cwd=REPO_ROOT, capture=True)
        if not wait_health(f"{APP_URL}/api/health", timeout_s=300):
            print("❌ app banc non healthy après restart")
            return 1
        time.sleep(10)  # tick cert_sync du boot + register stable
        # FORCE_REPLACE_APP : le re-register post-restart a REMPLACÉ l'entrée
        # (nouvelle id, repassée pending) → approve + assign sur l'id FRAIS.
        approve_app(admin_token, banc_slug("canary-socle"))
        app_id = fetch_app_id_by_slug(admin_token, banc_slug("canary-socle"))
        assign_admin_role(admin_token, banc_slug("canary-socle"), app_id)
        # Token REEMIS : le claim `apps` est figé à l'émission, il doit
        # inclure l'app banc pour que require_role('admin') passe.
        admin_token = login_admin()
        repush_dependencies(f"{banc_slug('canary-socle')}-api",
                            banc_slug("canary-socle"))

        peer_slug = None
        if with_telephonie:
            boot_telephonie(capture=True)
            if not wait_health("http://localhost:19110/api/health", timeout_s=300):
                print("❌ telephonie-banc non healthy (300s)")
                return 1
            print("✅ telephonie-banc healthy sur :19110")
            approve_app(admin_token, banc_slug("telephonie"))
            peer_slug = banc_slug("telephonie")
            time.sleep(8)  # reconnect + discovery du pair

        print("▶️  POST /api/validation/run?profile=full …")
        status, report = run_validation(admin_token)
        if status != 200:
            print(f"❌ run validation: HTTP {status} {str(report)[:300]}")
            return 1
        if with_telephonie and peer_slug:
            report = run_cross_checks(report,
                                      canary_container=f"{banc_slug('canary-socle')}-api",
                                      canary_slug=banc_slug("canary-socle"),
                                      peer_slug=peer_slug)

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
        teardown(keep=keep, with_telephonie=with_telephonie)


def main(argv: list) -> int:
    keep = "--keep" in argv
    skip_hub = "--skip-hub-boot" in argv
    with_telephonie = "--with-telephonie" in argv
    return run_full_banc(keep=keep, skip_hub_boot=skip_hub,
                         with_telephonie=with_telephonie)




def _env_banc_value(env_path: Path, key: str) -> str:
    for line in env_path.read_text().splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
