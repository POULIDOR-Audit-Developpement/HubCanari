"""Check cert_sync — état PKI local (server.crt/key/ca.crt) : présence + fraîcheur."""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from validation.models import ValidationContext

CERT_FILES = {"cert": "server.crt", "key": "server.key", "ca": "ca.crt"}


def make_self_signed_cert(days: int = 90) -> str:
    """Certificat auto-signé PEM valide `days` jours (pour SSL_DIR de test)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.datetime.now(datetime.timezone.utc)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "canary-test")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def make_ctx() -> ValidationContext:
    return ValidationContext(profile="safe", peer_slug="telephonie-test",
                             admin_token="Bearer x", http=None, timeout_s=5.0)


class TestCertSyncCheck:
    async def test_valid_certs_pass(self, tmp_path, monkeypatch):
        import os
        for _, filename in CERT_FILES.items():
            (tmp_path / filename).write_text(make_self_signed_cert(90)
                                             if filename.endswith(".crt") else "KEY")
        monkeypatch.setenv("SSL_DIR", str(tmp_path))
        from validation.checks.cert_sync import cert_sync_check
        result = await cert_sync_check(make_ctx())
        assert result.status == "pass", result.details
        assert result.details["expires_in_days"] >= 89

    async def test_missing_cert_fails(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SSL_DIR", str(tmp_path))  # vide
        from validation.checks.cert_sync import cert_sync_check
        result = await cert_sync_check(make_ctx())
        assert result.status == "fail"
        assert "server.crt" in result.details.get("error", "")

    async def test_expiring_soon_warns(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SSL_DIR", str(tmp_path))
        for _, filename in CERT_FILES.items():
            (tmp_path / filename).write_text(make_self_signed_cert(5)
                                             if filename.endswith(".crt") else "KEY")
        from validation.checks.cert_sync import cert_sync_check
        result = await cert_sync_check(make_ctx())
        assert result.status == "warn"
        assert result.details["expires_in_days"] <= 5
