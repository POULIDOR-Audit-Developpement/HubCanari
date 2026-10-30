"""Runner de validation — exécution SÉQUENTIELLE des checks (stabilité du rapport,
charge minimale), timeout par check, rapport JSON canonique persisté en mémoire.
"""
import asyncio
import time
from typing import Awaitable, Callable, Optional

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from hub_socle.config import get_settings

from validation.models import CheckResult, ValidationContext, utcnow_iso

# (mode, severity, check_fn) — rempli par les tasks checks (registration, auth_jwt…)
CHECKS: list[tuple[str, str, Callable[[ValidationContext], Awaitable[CheckResult]]]] = []

# Dernier rapport exécuté (GET /api/validation/report) — mémoire process.
_last_report: Optional[dict] = None


async def _run_one(mode: str, severity: str, check_fn, ctx: ValidationContext) -> CheckResult:
    start = time.monotonic()
    # Budget par check : override optionnel via attribut `check_timeout`
    # (ex. sse_stream : le ping Hub ~15 s × 2 connexions), sinon ctx.timeout_s.
    budget = float(getattr(check_fn, "check_timeout", 0) or ctx.timeout_s)
    try:
        result = await asyncio.wait_for(check_fn(ctx), timeout=budget)
    except asyncio.TimeoutError:
        elapsed = int((time.monotonic() - start) * 1000)
        return CheckResult(check=check_fn.__name__.removesuffix("_check"),
                           status="fail", severity=severity, mode=mode,
                           duration_ms=elapsed, details={"timeout": True})
    except Exception as exc:  # un check qui plante ne casse jamais le run
        elapsed = int((time.monotonic() - start) * 1000)
        return CheckResult(check=check_fn.__name__.removesuffix("_check"),
                           status="fail", severity=severity, mode=mode,
                           duration_ms=elapsed, details={"error": repr(exc)})
    return result


async def run_validation(app: FastAPI, profile: str, admin_token: str) -> dict:
    """Exécute les checks du profil demandé, séquentiellement, et retourne le rapport.

    timeout/exception par check => CheckResult(status="fail") — jamais de propagation.
    """
    settings = get_settings()
    started_at = utcnow_iso()
    overall_start = time.monotonic()
    results: list[CheckResult] = []

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           timeout=settings.VALIDATION_CHECK_TIMEOUT + 5.0) as http:
        for mode, severity, check_fn in CHECKS:
            if profile != "full" and mode != "safe":
                continue
            ctx = ValidationContext(
                profile=profile,
                peer_slug=settings.M2M_PEER_SLUG,
                admin_token=admin_token,
                http=http,
                timeout_s=settings.VALIDATION_CHECK_TIMEOUT,
            )
            results.append(await _run_one(mode, severity, check_fn, ctx))

    summary = {
        "pass": sum(1 for r in results if r.status == "pass"),
        "fail": sum(1 for r in results if r.status == "fail"),
        "warn": sum(1 for r in results if r.status == "warn"),
        "total": len(results),
        "duration_ms": int((time.monotonic() - overall_start) * 1000),
    }
    report = {
        "started_at": started_at,
        "profile": profile,
        "results": results,  # CheckResult (dataclass) — sérialisés par la couche route
        "summary": summary,
    }
    global _last_report
    _last_report = report
    return report
