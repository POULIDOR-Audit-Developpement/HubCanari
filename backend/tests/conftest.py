# SPDX-License-Identifier: MIT
# Copyright (C) 2026 POULIDOR Audit & Développement (Valérian Poulidor)

"""
Configuration pytest pour l'app fine HUBapp Template.

Herméticité (REFERENCE-APP-FINE.md §4) :
- l'env est positionné AVANT tout import (settings évalués au 1er import),
  par ÉCRASEMENT (jamais setdefault — un env atelier ne doit pas fuir ici) ;
- le vrai lifespan ASGI est exécuté via app.router.lifespan_context ;
- l'auth est mockée au niveau hub_socle.auth.hub_auth ;
- offline déterministe : HUB/PG pointent 127.0.0.1:1 (défaillance instantanée).

Sans le socle (runner CI : hub_socle absent, suite lancée par `pytest -m "not socle"`) :
ce conftest doit quand même SE CHARGER (import tolérant) ; ses fixtures dépendantes
lèvent pytest.skip et les items marqués `socle` sont sautés par le hook de collection.
"""
import pytest
import asyncio
import importlib
import importlib.util
import json
import os
import re
import tempfile
from pathlib import Path
from typing import AsyncGenerator, Generator
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport

import sys
sys.path.insert(0, '.')

# Créer un répertoire temporaire pour le storage AVANT tout import (socle lit
# UPLOADS_DIR au 1er import).
_test_uploads_dir = tempfile.mkdtemp(prefix="app_uploads_")
os.environ["UPLOADS_DIR"] = _test_uploads_dir

# Endpoints démo /api/tests/* désactivés (l'app n'en dépend pas ; items,
# core et preferences sont toujours montés par le socle).
os.environ["ENABLE_DEMO_ENDPOINTS"] = "false"

# Identité de l'app, LUE À L'EXÉCUTION (zéro identité dans les copies) : `backend/tests`
# est livré byte-identique par le gabarit, il ne porte donc que des défauts neutres.
# Résolution de chaque valeur (slug, nom, type attendu du certificat) :
#   1. l'environnement — `.env` est `include`-é puis exporté par le Makefile (`make test`),
#      lu par compose (`make test-docker`) : APP_SLUG, APP_NAME, APP_KIND ;
#   2. le certificat Hub du dépôt (`hub-app.yaml` à la racine) — la CI d'une app générée
#      lance pytest sans make ni `.env` (spec « copies pures » §6.3 : « lu depuis
#      hub-app.yaml (ou l'env) ») ;
#   3. les défauts neutres du gabarit (image api : ni `.env` ni hub-app.yaml).
# APP_KIND = type attendu du certificat (`spec.type`) : business | tool.
def _hub_certificate() -> tuple[str, str, str] | None:
    """(slug, nom, type) du certificat Hub — None s'il est absent (image api).

    Lecture ligne à ligne, stdlib seul (le conftest doit se charger partout). `name`
    est écrit par INITIALISE en chaîne JSON (json.dumps), d'où json.loads.
    """
    try:
        text = (Path(__file__).resolve().parents[2] / "hub-app.yaml").read_text(encoding="utf-8")
    except OSError:
        return None

    def field(key: str) -> str:
        match = re.search(rf"^\s*{key}:[ \t]*(.+?)[ \t]*$", text, re.MULTILINE)
        if match is None:
            return ""
        value = match.group(1)
        if value.startswith('"'):
            try:
                return json.loads(value)
            except ValueError:
                pass
        return value.strip("\"'")

    slug = field("slug")
    return (slug, field("name"), field("type")) if slug else None


_CERTIFICATE = _hub_certificate() or ("mon-app", "Mon Application", "business")
APP_SLUG = os.environ.get("APP_SLUG") or _CERTIFICATE[0]
APP_NAME = os.environ.get("APP_NAME") or _CERTIFICATE[1]
EXPECTED_TYPE = os.environ.get("APP_KIND") or _CERTIFICATE[2]
# Le socle évalue ses settings au 1er import : il doit voir la même identité que les tests.
os.environ["APP_SLUG"] = APP_SLUG

# Offline déterministe (settings cachés au 1er import du socle).
os.environ["HUB_HOST"] = os.environ["HUB_INTERNAL_HOST"] = "127.0.0.1"
os.environ["HUB_API_PORT"] = os.environ["POSTGRES_PORT"] = "1"
os.environ["POSTGRES_HOST"] = "127.0.0.1"

# Socle présent ? hub_socle est ABSENT du runner CI (ni sur PyPI ni dans ce
# dépôt) : la suite y tourne avec `pytest -m "not socle"` (marqueur déclaré dans
# pytest.ini). Import tolérant : sans le paquet, les fixtures dépendantes
# lèvent pytest.skip (_require_socle) et le hook pytest_collection_modifyitems
# saute les items marqués `socle`. sqlalchemy n'est pas installé là non plus ;
# il ne sert ici qu'aux fixtures DB (inutilisables sans `Base`) et hub_socle
# l'importe de toute façon : l'absence de l'un est celle de l'autre — même bloc.


def _optional_import(name: str, _find_spec=importlib.util.find_spec, _import=importlib.import_module):
    """None si le paquet est absent (runner CI) ; lève s'il est présent mais cassé.

    Un `except ImportError` global transformerait un socle cassé (dépendance
    manquante du paquet) en socle « absent » : toute la suite socle sautée,
    `make test` vert — un silence dangereux. Ici, présent = importé ou erreur.
    """
    if _find_spec(name) is None:
        return None
    return _import(name)


if _optional_import("hub_socle") is None or _optional_import("sqlalchemy") is None:
    HAVE_SOCLE = False
    # Restent définis pour les annotations de signatures ci-dessous.
    create_async_engine = AsyncSession = async_sessionmaker = None
    Base = get_db = get_settings = None
else:
    _sa_asyncio = importlib.import_module("sqlalchemy.ext.asyncio")
    create_async_engine = _sa_asyncio.create_async_engine
    AsyncSession = _sa_asyncio.AsyncSession
    async_sessionmaker = _sa_asyncio.async_sessionmaker
    _db = importlib.import_module("hub_socle.database")
    Base, get_db = _db.Base, _db.get_db
    get_settings = importlib.import_module("hub_socle.config").get_settings
    HAVE_SOCLE = True


def _require_socle() -> None:
    """Fixture dépendante du socle demandée sans le paquet → skip, jamais un NameError."""
    if not HAVE_SOCLE:
        pytest.skip("hub_socle absent")


# ============================================================
# FIXTURES DE BASE
# ============================================================

@pytest.fixture(scope="session")
def event_loop() -> Generator:
    """Crée un event loop pour les tests async."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def settings():
    """Settings de test."""
    _require_socle()
    return get_settings()


@pytest.fixture(scope="session")
def app():
    """L'app fine du template (backend/main.py) — le livrable testé."""
    _require_socle()
    import main
    return main.app


@pytest.fixture
def app_identity() -> tuple[str, str, str]:
    """(slug, nom, type attendu du certificat) de l'app courante — lue à l'exécution.

    Toute assertion d'identité des tests livrés passe par ici : aucune identité d'app
    n'est écrite en dur dans `backend/tests` (INITIALISE n'y substitue plus rien).
    """
    return (APP_SLUG, APP_NAME, EXPECTED_TYPE)


# ============================================================
# DATABASE FIXTURES
# ============================================================

@pytest.fixture
async def async_engine():
    """Engine SQLite en mémoire pour les tests unitaires."""
    _require_socle()
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest.fixture
async def db_session(async_engine) -> AsyncGenerator[AsyncSession, None]:
    """Session de test."""
    _require_socle()
    async_session_maker = async_sessionmaker(
        async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_session_maker() as session:
        yield session


# ============================================================
# AUTH FIXTURES (Mock)
# ============================================================

@pytest.fixture
def mock_hub_client():
    """Mock du client Hub."""
    _require_socle()
    with patch('hub_socle.hub_client.hub_client') as mock:
        mock.register = AsyncMock(return_value=True)
        mock.fetch_jwks = AsyncMock(return_value={"keys": []})
        mock.fetch_public_key = AsyncMock(return_value="-----BEGIN PUBLIC KEY-----\nMOCK\n-----END PUBLIC KEY-----")
        mock.get_m2m_token = AsyncMock(return_value="mock_m2m_token")
        yield mock


@pytest.fixture
def mock_hub_auth():
    """Mock de l'authentification Hub (au niveau socle)."""
    _require_socle()
    with patch('hub_socle.auth.hub_auth') as mock:
        mock.initialize = AsyncMock()
        mock.decode_token = MagicMock()
        yield mock


def create_mock_token(
    username: str = "testuser",
    app_role: str = "user",
    token_type: str = "user"
):
    """Helper pour créer un TokenPayload mock."""
    _require_socle()
    from hub_socle.auth import TokenPayload

    return TokenPayload(
        sub=username,
        apps={get_settings().APP_SLUG: app_role} if app_role else {},
        token_type=token_type,
        exp=9999999999,
        iat=1000000000,
        jti="test-token-id"
    )


# ============================================================
# API CLIENT FIXTURES
# ============================================================

@pytest.fixture
async def app_with_db(app, db_session, mock_hub_client, mock_hub_auth):
    """App avec la session DB injectée."""
    _require_socle()
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    yield app

    app.dependency_overrides.clear()


@pytest.fixture
async def client(app_with_db) -> AsyncGenerator[AsyncClient, None]:
    """Client HTTP non authentifié."""
    transport = ASGITransport(app=app_with_db)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def authenticated_client(app_with_db, mock_hub_auth) -> AsyncGenerator[AsyncClient, None]:
    """Client authentifié utilisateur standard."""
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="testuser",
        app_role="user"
    )

    transport = ASGITransport(app=app_with_db)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": "Bearer mock_token"}
    ) as ac:
        yield ac


@pytest.fixture
async def admin_client(app_with_db, mock_hub_auth) -> AsyncGenerator[AsyncClient, None]:
    """Client authentifié admin."""
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="admin",
        app_role="admin"
    )

    transport = ASGITransport(app=app_with_db)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": "Bearer admin_mock_token"}
    ) as ac:
        yield ac


@pytest.fixture
def mock_m2m_token():
    """Token M2M mock (service account)."""
    _require_socle()
    from hub_socle.auth import TokenPayload

    return TokenPayload(
        sub="sa_test_service_account",
        apps={get_settings().APP_SLUG: "service"},
        token_type="m2m",
        exp=9999999999,
        iat=1000000000,
        jti="test-m2m-token-id"
    )


@pytest.fixture
async def m2m_client(client, mock_hub_auth, mock_m2m_token) -> AsyncGenerator[AsyncClient, None]:
    """Client authentifié M2M (service account)."""
    mock_hub_auth.decode_token.return_value = mock_m2m_token

    client.headers["Authorization"] = "Bearer mock_m2m_token"
    yield client


# ============================================================
# SANS LE SOCLE (runner CI)
# ============================================================

def pytest_collection_modifyitems(config, items):
    """hub_socle absent : les items marqués `socle` sont sautés, jamais en erreur.

    La CI passe aussi `-m "not socle"` (désélection) ; ce hook reste la garde
    d'un `pytest` lancé sans le marqueur sur un hôte sans le socle."""
    if HAVE_SOCLE:
        return
    skip_socle = pytest.mark.skip(reason="hub_socle absent")
    for item in items:
        if any(m.name == "socle" for m in item.iter_markers()):
            item.add_marker(skip_socle)
