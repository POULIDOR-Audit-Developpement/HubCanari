"""Contrats du module validation — CheckResult (sortie) et ValidationContext (entrée)."""
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class CheckResult:
    """Résultat normalisé d'un check de validation.

    status : "pass" | "fail" | "warn"
    severity : "critical" | "warn" — critical fail => échec du run (exit != 0)
    mode : "safe" | "full" — full = banc uniquement (jamais sur prod)
    """
    check: str
    status: str
    severity: str
    mode: str
    duration_ms: int
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "check": self.check,
            "status": self.status,
            "severity": self.severity,
            "mode": self.mode,
            "duration_ms": self.duration_ms,
            "details": self.details,
        }


@dataclass
class ValidationContext:
    """Contexte passé à chaque check par le runner.

    http : client httpx branché sur l'app elle-même (ASGITransport) —
    les checks qui s'auto-sondent (health, backup round-trip) l'utilisent.
    """
    profile: str                 # "safe" | "full"
    peer_slug: str               # get_settings().M2M_PEER_SLUG
    admin_token: str             # jeton Bearer de l'appelant du run
    http: httpx.AsyncClient
    timeout_s: float             # get_settings().VALIDATION_CHECK_TIMEOUT
