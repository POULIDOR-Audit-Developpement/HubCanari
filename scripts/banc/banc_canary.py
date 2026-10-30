#!/usr/bin/env python3
"""Banc E2E canary-socle — Hub de test isolé (jamais les noms/port prod).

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
POULIDOR_ROOT = REPO_ROOT.parent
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
        "APP_WHITELIST_NETWORKS": "10.99.0.0/16,172.16.0.0/12",
        "APP_PORT_API_START": "19000",
        "APP_PORT_API_END": "19499",
        "APP_PORT_FRONTEND_START": "14200",
        "APP_PORT_FRONTEND_END": "14699",
        "HOST_UID": str(os.getuid()),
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
        "HTTPS_ENABLED": "false",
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
    overrides["HUB_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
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


def boot_hub(hub_base: Path = HUB_BASE_DIR, capture: bool = False) -> None:
    write_hub_env(hub_base)
    _run(["docker", "compose", "-p", HUB_PROJECT,
          "-f", "docker-compose.yml", "-f", "docker-compose.test.yml",
          "--env-file", ".env.banc", "up", "-d", "--build"],
         cwd=hub_base, capture=capture)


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
    _run(["docker", "compose", "-p", APP_PROJECT, "--env-file", ".env.banc",
          "down", "-v"], cwd=app_dir, capture=capture)
    _run(["docker", "compose", "-p", HUB_PROJECT,
          "-f", "docker-compose.yml", "-f", "docker-compose.test.yml",
          "--env-file", ".env.banc", "down", "-v"], cwd=hub_base, capture=capture)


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


if __name__ == "__main__":
    print("Orchestrateur complet : voir Task 9 (run + rapport).")
