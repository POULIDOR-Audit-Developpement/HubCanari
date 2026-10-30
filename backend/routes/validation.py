"""Endpoints de validation du socle : POST /api/validation/run, GET /api/validation/report.

- profile=safe (défaut) : checks non intrusifs — exécutable sur le Hub de prod.
- profile=full : banc uniquement — refusé (403) hors banc via VALIDATION_ALLOW_FULL.
Auth : rôle admin requis (require_role).
"""
from fastapi import APIRouter, Depends, Query, Request
from hub_socle.auth import require_role
from hub_socle.auth import TokenPayload
from hub_socle.config import get_settings
from starlette.responses import JSONResponse

from validation import runner
from validation import checks  # noqa: F401  # enregistre les checks dans runner.CHECKS

router = APIRouter(prefix="/api/validation", tags=["Validation socle"])


@router.post("/run")
async def run_validation_endpoint(
    request: Request,
    profile: str = Query("safe", pattern="^(safe|full)$"),
    sa: TokenPayload = Depends(require_role("admin")),
):
    from main import app  # l'app elle-même (self-sondage des checks)

    settings = get_settings()
    if profile == "full" and not settings.VALIDATION_ALLOW_FULL:
        return JSONResponse(
            status_code=403,
            content={"detail": "profile=full réservé au banc (VALIDATION_ALLOW_FULL=false)"},
        )
    admin_token = request.headers.get("Authorization", "")
    report = await runner.run_validation(app, profile, admin_token=admin_token)
    return report


@router.get("/report")
async def last_report(sa: TokenPayload = Depends(require_role("admin"))):
    if runner._last_report is None:
        return JSONResponse(status_code=404, content={"detail": "Aucun rapport — lancez POST /api/validation/run"})
    return runner._last_report
