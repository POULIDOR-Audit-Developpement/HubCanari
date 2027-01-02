"""Check auth_jwt — crypto JWT RÉELLE : JWKS servi par un vrai endpoint HTTP,
récupéré par PyJWKClient (refresh_jwks_cache), signature vérifiée par decode_token.
"""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

import time
from types import SimpleNamespace

import jwt
from fastapi import HTTPException
from hub_socle.auth import JWKSKeyUnknownError, hub_auth
from hub_socle.config import get_settings
from hub_socle.hub_client import hub_client

from tests.metier.fixtures_rsa import make_rsa_jwks
from tests.metier.fake_hub import build_fake_hub_app, serve_fake_hub
from validation.models import ValidationContext


@pytest.fixture
async def fake_hub_rsa(monkeypatch, tmp_path):
    """Hub de test avec JWKS kid-1 + settings.hub_api_internal_url pointé dessus."""
    jwks, pem = make_rsa_jwks("kid-1")
    hub_app = build_fake_hub_app(jwks)
    server, task, url = await serve_fake_hub(hub_app)
    monkeypatch.setattr("hub_socle.config.Settings.hub_api_internal_url",
                        property(lambda self: url))
    monkeypatch.setattr("hub_socle.auth.JWKS_PERSISTENT_CACHE_PATH",
                        tmp_path / "jwks_cache.json")
    get_settings.cache_clear()
    yield SimpleNamespace(url=url, pem=pem, jwks=jwks)
    server.should_exit = True
    await task
    get_settings.cache_clear()


def _sign(pem: str, kid: str, sub: str = "jwt-user") -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": sub,
            "type": "user",
            "apps": {get_settings().APP_SLUG: "user"},
            "exp": now + 300,
            "iat": now,
            "jti": "test-jti",
        },
        pem,
        algorithm="RS256",
        headers={"kid": kid},
    )


def _make_ctx(token: str) -> ValidationContext:
    return ValidationContext(profile="safe", peer_slug="telephonie-test",
                             admin_token=token, http=None, timeout_s=5.0)


@pytest.fixture(autouse=True)
def _no_reconnect(monkeypatch):
    """Un kid inconnu déclenche hub_auth.schedule_reconnect — neutralisé (pas de réseau)."""
    monkeypatch.setattr(hub_auth, "schedule_reconnect", lambda *a, **k: None)


class TestAuthJwtCheck:
    async def test_real_token_validates(self, fake_hub_rsa, monkeypatch):
        monkeypatch.setattr(hub_client, "fetch_jwks",
                            __import__("unittest.mock", fromlist=["AsyncMock"]).AsyncMock(
                                return_value=fake_hub_rsa.jwks))
        from validation.checks.auth_jwt import auth_jwt_check
        token = _sign(fake_hub_rsa.pem, "kid-1")
        result = await auth_jwt_check(_make_ctx(token))
        assert result.status == "pass", result.details
        assert result.details["sub"] == "jwt-user"
        assert result.details["kid"] == "kid-1"

    async def test_tampered_token_rejected(self, fake_hub_rsa, monkeypatch):
        monkeypatch.setattr(hub_client, "fetch_jwks",
                            __import__("unittest.mock", fromlist=["AsyncMock"]).AsyncMock(
                                return_value=fake_hub_rsa.jwks))
        from validation.checks.auth_jwt import auth_jwt_check
        token = _sign(fake_hub_rsa.pem, "kid-1")
        header, payload, signature = token.split(".")
        tampered = f"{header}.{payload}.AAAA{signature[4:]}"  # signature cassée
        result = await auth_jwt_check(_make_ctx(tampered))
        assert result.status == "fail"
        assert "error" in result.details

    async def test_unknown_kid_rejected(self, fake_hub_rsa, monkeypatch):
        """Token signé par une clé ABSENTE du jwks servi → fail (Review Focus #1)."""
        monkeypatch.setattr(hub_client, "fetch_jwks",
                            __import__("unittest.mock", fromlist=["AsyncMock"]).AsyncMock(
                                return_value=fake_hub_rsa.jwks))
        from validation.checks.auth_jwt import auth_jwt_check
        _, other_pem = make_rsa_jwks("kid-2")  # pas dans le jwks du fake hub
        token = _sign(other_pem, "kid-2")
        result = await auth_jwt_check(_make_ctx(token))
        assert result.status == "fail"
        assert "kid" in str(result.details.get("error", "")).lower() or \
            "kid" in str(result.details.get("error", ""))

    async def test_empty_jwks_fails_fast(self, fake_hub_rsa, monkeypatch):
        monkeypatch.setattr(hub_client, "fetch_jwks",
                            __import__("unittest.mock", fromlist=["AsyncMock"]).AsyncMock(
                                return_value={"keys": []}))
        from validation.checks.auth_jwt import auth_jwt_check
        token = _sign(fake_hub_rsa.pem, "kid-1")
        result = await auth_jwt_check(_make_ctx(token))
        assert result.status == "fail"
        assert "jwks" in result.details.get("error", "").lower()
