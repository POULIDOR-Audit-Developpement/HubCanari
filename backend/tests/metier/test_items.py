"""
Tests CRUD /api/items — Canary Socle (miroir du jeu canari, 7 tests).

Le test 2-sessions est la preuve du commit explicite : handler appelé
directement avec une session A (SQLite fichier), lecture IMMÉDIATE par une
session B indépendante — l'écriture doit être visible sans attendre aucun
teardown de get_db (miroir test_commit_visibility.py du pilote /
test_get_db_write_visibility.py du socle 2.22.5).
"""
import pytest

pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import models
import main  # noqa: F401  # enregistre les champs Settings métier (ITEMS_MAX_NAME_LENGTH)
from hub_socle.auth import TokenPayload
from hub_socle.config import get_settings
from routes.items import create_item
from schemas import ItemCreate


def _token(username: str, app_role: str = "user") -> TokenPayload:
    """TokenPayload stub — identique au helper conftest.create_mock_token."""
    return TokenPayload(
        sub=username,
        apps={get_settings().APP_SLUG: app_role},
        token_type="user",
        exp=9999999999,
        iat=1000000000,
        jti=f"test-token-{username}",
    )


async def test_health_exposes_socle_version(client):
    """Miroir template : comparaison DYNAMIQUE à hub_socle.__version__ —
    un littéral casserait à chaque bump de socle (2.29.0 → 2.29.1 observé)."""
    from hub_socle import __version__ as socle_version

    r = await client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["app"] == "canary-socle"
    assert body["socle_version"] == socle_version


async def test_create_item_visible_by_independent_session(db):
    """Pattern 2-sessions get_db : l'item créé par le POST doit être VISIBLE
    par une autre session dès le retour du handler (preuve du commit
    explicite — sinon un client qui enchaîne écriture -> lecture reçoit 404)."""
    # 1. Handler appelé directement avec une session A (SQLite fichier)
    async with db() as db_a:
        resp = await create_item(
            payload=ItemCreate(name="visible"), user=_token("alice"), db=db_a
        )
        assert resp.id
        assert resp.owner == "alice"

    # 2. Lecture immédiate avec une session B INDÉPENDANTE
    async with db() as db_b:
        row = (
            await db_b.execute(
                select(models.Item).where(models.Item.owner == "alice")
            )
        ).scalar_one_or_none()
        assert row is not None, (
            "POST /api/items invisible par une autre session après le retour "
            "du handler (écriture restée non commitée dans la transaction A)"
        )
        assert row.name == "visible"


async def test_create_item_via_api_201(authenticated_client):
    r = await authenticated_client.post("/api/items", json={"name": "Premier item"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Premier item"
    assert body["owner"] == "alice"
    assert body["created_at"]
    # visible dans la liste
    r = await authenticated_client.get("/api/items")
    assert r.status_code == 200
    assert any(i["name"] == "Premier item" for i in r.json())


async def test_list_items_filtered_by_owner(db, app_with_db, mock_hub_auth):
    """Cloisonnement owner : la liste de alice n'expose pas l'item de bob."""
    async with db() as session:
        await create_item(
            payload=ItemCreate(name="de-bob"), user=_token("bob"), db=session
        )

    mock_hub_auth.decode_token.return_value = _token("alice")
    async with app_with_db.router.lifespan_context(app_with_db):
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db),
            base_url="http://t",
            headers={"Authorization": "Bearer t"},
        ) as c:
            r = await c.get("/api/items")
    assert r.status_code == 200
    names = [i["name"] for i in r.json()]
    assert "de-bob" not in names


async def test_create_item_name_too_long_422(authenticated_client):
    limit = get_settings().ITEMS_MAX_NAME_LENGTH
    r = await authenticated_client.post("/api/items", json={"name": "x" * (limit + 1)})
    assert r.status_code == 422
    assert str(limit) in r.text


async def test_get_unknown_item_404(authenticated_client):
    r = await authenticated_client.get("/api/items/id-inconnu")
    assert r.status_code == 404
    assert "introuvable" in r.json()["detail"].lower()


async def test_delete_item_then_404(authenticated_client):
    r = await authenticated_client.post("/api/items", json={"name": "a-supprimer"})
    item_id = r.json()["id"]
    r = await authenticated_client.delete(f"/api/items/{item_id}")
    assert r.status_code == 200
    assert "supprimé" in r.json()["message"].lower()
    r = await authenticated_client.get(f"/api/items/{item_id}")
    assert r.status_code == 404
