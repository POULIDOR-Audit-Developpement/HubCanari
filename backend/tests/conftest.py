"""
Configuration pytest — Canary Socle.

Herméticité (pattern canari / HUBsocle backend) : l'env est positionné AVANT
tout import (settings évalués au 1er import), par ÉCRASEMENT — jamais
setdefault, sinon un env atelier (ex. APP_SLUG=...-ws) fuirait dans les tests.
"""
import asyncio
import os
import sys
import tempfile
from typing import AsyncGenerator, Generator
from unittest.mock import AsyncMock, MagicMock, patch

_test_uploads_dir = tempfile.mkdtemp(prefix="canary-socle_uploads_")
os.environ["UPLOADS_DIR"] = _test_uploads_dir
os.environ["APP_SLUG"] = "canary-socle"
os.environ["ENABLE_DEMO_ENDPOINTS"] = "false"
# Offline déterministe : aucun appel réseau réel (Hub/DB) — échec instantané.
# NB : le lifespan socle est conçu pour tourner en mode dégradé sans Hub ni DB.
os.environ["HUB_HOST"] = "127.0.0.1"
os.environ["HUB_INTERNAL_HOST"] = "127.0.0.1"
os.environ["HUB_API_PORT"] = "1"
os.environ["POSTGRES_HOST"] = "127.0.0.1"
os.environ["POSTGRES_PORT"] = "1"

# === Validation socle (module validation) ===
import hub_socle  # OK avant imports métier : la lib ne lit pas l'env à l'import

os.environ["APP_SOCLE_VERSION"] = hub_socle.__version__
os.environ["M2M_PEER_SLUG"] = "telephonie-test"
os.environ["VALIDATION_ALLOW_FULL"] = "true"
os.environ["VALIDATION_CHECK_TIMEOUT"] = "10"
os.environ["NOTIF_TEST_USER"] = "banc-test"
os.environ["SSL_DIR"] = tempfile.mkdtemp(prefix="canary_ssl_")

sys.path.insert(0, ".")

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import models  # noqa: F401  # enregistre les modèles métier sur Base

from hub_socle.database import Base, get_db
from hub_socle.config import get_settings


@pytest.fixture(scope="session")
def event_loop() -> Generator:
    """Crée un event loop pour les tests async."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


def create_mock_token(
    username: str = "testuser",
    app_role: str = "user",
    token_type: str = "user",
):
    """Helper pour créer un TokenPayload mock."""
    from hub_socle.auth import TokenPayload

    return TokenPayload(
        sub=username,
        apps={get_settings().APP_SLUG: app_role} if app_role else {},
        token_type=token_type,
        exp=9999999999,
        iat=1000000000,
        jti="test-token-id",
    )


@pytest.fixture
def mock_hub_auth():
    """Mock de l'authentification Hub."""
    with patch("hub_socle.auth.hub_auth") as mock:
        mock.initialize = AsyncMock()
        mock.decode_token = MagicMock()
        yield mock


@pytest.fixture
async def db(tmp_path) -> AsyncGenerator[async_sessionmaker, None]:
    """Sessionmaker sur SQLite FICHIER — sessions indépendantes à vraies
    transactions isolées. (SQLite :memory: est inutilisable pour le test
    2-sessions : StaticPool partagerait une seule connexion et masquerait
    les écritures non commitées.)"""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/test.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
async def app_with_db(db, mock_hub_auth):
    """App réelle (VRAI lifespan) avec la dépendance get_db -> SQLite fichier."""
    from main import app

    async def override_get_db():
        async with db() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app_with_db) -> AsyncGenerator[AsyncClient, None]:
    """Client HTTP + VRAI lifespan ASGI (app.router.lifespan_context —
    pattern HUBsocle backend/tests/test_create_app.py)."""
    async with app_with_db.router.lifespan_context(app_with_db):
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db), base_url="http://test"
        ) as ac:
            yield ac


@pytest.fixture
async def authenticated_client(app_with_db, mock_hub_auth) -> AsyncGenerator[AsyncClient, None]:
    """Client authentifié avec un utilisateur standard (alice, rôle user)."""
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="alice", app_role="user"
    )
    async with app_with_db.router.lifespan_context(app_with_db):
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db),
            base_url="http://test",
            headers={"Authorization": "Bearer mock_token"},
        ) as ac:
            yield ac


@pytest.fixture
async def admin_client(app_with_db, mock_hub_auth) -> AsyncGenerator[AsyncClient, None]:
    """Client authentifié admin (root, rôle admin) — endpoints de gestion/validation."""
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="root", app_role="admin"
    )
    async with app_with_db.router.lifespan_context(app_with_db):
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db),
            base_url="http://test",
            headers={"Authorization": "Bearer mock_admin_token"},
        ) as ac:
            yield ac
