"""Checks de validation — 1 module = 1 mécanisme du socle, signature commune :

    async def <mecanisme>_check(ctx: ValidationContext) -> CheckResult: ...

Ce package enregistre ses checks dans runner.CHECKS à l'import (importé par
routes/validation.py → actifs dès le boot de l'app).
"""
from validation import runner as _runner
from validation.checks.auth_jwt import auth_jwt_check
from validation.checks.cert_sync import cert_sync_check
from validation.checks.m2m_call import m2m_call_check
from validation.checks.m2m_discovery import m2m_discovery_check
from validation.checks.registration import registration_check
from validation.checks.socle_parity import socle_parity_check

_runner.CHECKS.extend([
    ("safe", "critical", registration_check),
    ("safe", "critical", auth_jwt_check),
    ("safe", "critical", socle_parity_check),
    ("safe", "critical", m2m_discovery_check),
    ("safe", "warn", m2m_call_check),
    ("safe", "warn", cert_sync_check),
])
