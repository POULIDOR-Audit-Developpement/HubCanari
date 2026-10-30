"""Checks de validation — 1 module = 1 mécanisme du socle, signature commune :

    async def <mecanisme>_check(ctx: ValidationContext) -> CheckResult: ...

Ce package enregistre ses checks dans runner.CHECKS à l'import (importé par
routes/validation.py → actifs dès le boot de l'app).
"""
from validation import runner as _runner
from validation.checks.auth_jwt import auth_jwt_check
from validation.checks.registration import registration_check
from validation.checks.socle_parity import socle_parity_check

_runner.CHECKS.extend([
    ("safe", "critical", registration_check),
    ("safe", "critical", auth_jwt_check),
    ("safe", "critical", socle_parity_check),
])
