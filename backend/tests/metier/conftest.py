# Conftest des tests métier : surcharge des fixtures du conftest racine dont la
# signature diffère — `db` (SQLite FICHIER par test, sessions indépendantes à
# vraies transactions), `app_with_db` / `client` / `authenticated_client` /
# `admin_client` (VRAI lifespan ASGI via app.router.lifespan_context).
# L'identité (slug, nom) n'est PAS écrite ici : le conftest racine la résout
# à l'exécution (env / hub-app.yaml). Les variables du module validation sont
# posées AVANT tout premier get_settings() (cache lru au 1er appel) : les
# modules de ce dossier sont collectés avant les tests racine.
# Tolérant à l'absence du runtime (CI sans socle) : les modules de ce dossier
# sont marqués `socle` et sautés par le hook du conftest racine.
import os
import tempfile
from typing import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient

# Le socle et sqlalchemy sont absents du runner CI (ni PyPI ni ce dépôt) :
# imports gardés — sans le paquet, les fixtures dépendantes ne s'exécutent pas
# (les items sont sautés par le hook du conftest racine) et les noms restent
# définis pour les annotations. Présent mais cassé = erreur, jamais un skip.
import importlib.util

HAVE_SOCLE = importlib.util.find_spec("hub_socle") is not None

if HAVE_SOCLE:
    from sqlalchemy.ext.asyncio import (  # noqa: E402
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    import models  # noqa: E402,F401  # enregistre les modèles métier sur Base

    from hub_socle.database import Base, get_db  # noqa: E402
    from hub_socle.config import get_settings  # noqa: E402
    import hub_socle  # noqa: E402

    # === Module validation (canari) : env de test AVANT le 1er get_settings() ===
    os.environ["APP_SOCLE_VERSION"] = hub_socle.__version__
    os.environ["M2M_PEER_SLUG"] = "pair-test"
    os.environ["VALIDATION_ALLOW_FULL"] = "true"
    os.environ["VALIDATION_CHECK_TIMEOUT"] = "10"
    os.environ["NOTIF_TEST_USER"] = "banc-test"
    os.environ["SSL_DIR"] = tempfile.mkdtemp(prefix="validation_ssl_")


def create_mock_token(
    username: str = "testuser",
    app_role: str = "user",
    token_type: str = "user",
):
    """TokenPayload mock — apps={APP_SLUG: role}, aucune identité en littéral."""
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
async def db(tmp_path) -> AsyncGenerator["async_sessionmaker", None]:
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
