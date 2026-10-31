"""Checks de validation — 1 module = 1 mécanisme du socle, signature commune :

    async def <mecanisme>_check(ctx: ValidationContext) -> CheckResult: ...

Ce package enregistre ses checks dans runner.CHECKS à l'import (importé par
routes/validation.py → actifs dès le boot de l'app).
"""
from validation import runner as _runner
from validation.checks.auth_jwt import auth_jwt_check
from validation.checks.backup_restore import backup_restore_check
from validation.checks.cert_sync import cert_sync_check
from validation.checks.hubsync_events import hubsync_events_check
from validation.checks.audit_trail import audit_trail_check
from validation.checks.backup_hub import backup_hub_check
from validation.checks.file_transfert import file_transfert_check
from validation.checks.hub_health_view import hub_health_view_check
from validation.checks.m2m_call import m2m_call_check
from validation.checks.m2m_discovery import m2m_discovery_check
from validation.checks.notifications import notifications_check
from validation.checks.outbox import outbox_check
from validation.checks.registration import registration_check
from validation.checks.socle_parity import socle_parity_check
from validation.checks.sse_stream import sse_stream_check
from validation.checks.messages_lifecycle import messages_lifecycle_check
from validation.checks.oidc_full import oidc_full_check
from validation.checks.registry_advanced import registry_advanced_check
from validation.checks.sso_flow import sso_flow_check
from validation.checks.user_profiles import user_profiles_check

_runner.CHECKS.extend([
    # --- safe (prod + banc) ---
    ("safe", "critical", registration_check),
    ("safe", "critical", auth_jwt_check),
    ("safe", "critical", socle_parity_check),
    ("safe", "critical", m2m_discovery_check),
    ("safe", "warn", m2m_call_check),
    ("safe", "warn", cert_sync_check),
    ("safe", "critical", sso_flow_check),  # discovery passif sur prod ; flow OIDC en full
    # --- full (banc uniquement) ---
    ("full", "critical", sse_stream_check),
    ("full", "critical", notifications_check),
    ("full", "critical", backup_restore_check),
    ("full", "critical", outbox_check),
    ("full", "warn", hubsync_events_check),
    # --- extension (13-20) : ensemble des fonctionnalités Hub ---
    ("full", "critical", backup_hub_check),
    ("full", "critical", messages_lifecycle_check),
    ("full", "critical", oidc_full_check),
    ("safe", "critical", hub_health_view_check),
    ("full", "warn", file_transfert_check),
    ("safe", "warn", registry_advanced_check),
    ("safe", "warn", audit_trail_check),
    ("full", "warn", user_profiles_check),
])
