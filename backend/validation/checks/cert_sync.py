"""Check cert_sync — état PKI locale : présence server.crt/server.key/ca.crt
+ fraîcheur du certificat serveur (< 7 jours de validité restante → warn).
L'émission réelle (POST /api/apps/{slug}/cert/issue) est déclenchée par le banc.
"""
import time
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from hub_socle.cert_sync import CERT_FILES, _get_ssl_dir

from validation.models import CheckResult

EXPIRY_WARN_DAYS = 7


async def cert_sync_check(ctx) -> CheckResult:
    start = time.monotonic()

    def _done(status: str, details: dict) -> CheckResult:
        return CheckResult(check="cert_sync", status=status, severity="warn",
                           mode="safe",
                           duration_ms=int((time.monotonic() - start) * 1000),
                           details=details)

    ssl_dir: Path = _get_ssl_dir()
    missing = [name for field, name in CERT_FILES.items() if not (ssl_dir / name).exists()]
    if missing:
        return _done("fail", {"error": f"certificats absents dans {ssl_dir}: {missing}",
                              "ssl_dir": str(ssl_dir)})
    try:
        cert_pem = (ssl_dir / CERT_FILES["cert"]).read_bytes()
        cert = x509.load_pem_x509_certificate(cert_pem)
        expires_at = cert.not_valid_after_utc
        expires_in_days = int((expires_at - datetime.now(timezone.utc)).total_seconds() // 86400)
    except Exception as exc:
        return _done("fail", {"error": f"certificat illisible: {exc!r}",
                              "ssl_dir": str(ssl_dir)})
    if expires_in_days < EXPIRY_WARN_DAYS:
        return _done("warn", {"expires_in_days": expires_in_days,
                              "ssl_dir": str(ssl_dir)})
    return _done("pass", {"expires_in_days": expires_in_days, "ssl_dir": str(ssl_dir)})
