"""Jeu canari métier de l'app fine — le CRUD de référence : /api/items + la
sonde validation.

La preuve socle (health + socle_version, posture démo) reste dans le canari
racine du gabarit (test_app_fine_canary.py) ; ici, le contrat métier minimal :
- POST item (201) + visible en liste (cloisonnement owner) ;
- garde settings : ITEMS_MAX_NAME_LENGTH (422) ;
- cloisonnement owner : l'item d'autrui est 403 ;
- DELETE puis 404 ; la sonde validation exige le rôle admin (404 sans run).
"""
import pytest  # noqa: E402
pytest.importorskip("hub_socle")  # la CI d'app tourne sans le socle
pytestmark = pytest.mark.socle

from httpx import ASGITransport, AsyncClient

from hub_socle.config import get_settings


# 1. POST 201 + visible en liste, puis DELETE et absence
async def test_item_crud_via_api(authenticated_client):
    r = await authenticated_client.post("/api/items", json={"name": "canari métier"})
    assert r.status_code == 201
    item = r.json()
    r = await authenticated_client.get("/api/items")
    assert r.status_code == 200
    assert any(i["id"] == item["id"] for i in r.json())
    r = await authenticated_client.delete(f"/api/items/{item['id']}")
    assert r.status_code == 200
    r = await authenticated_client.get(f"/api/items/{item['id']}")
    assert r.status_code == 404


# 2. Garde settings : nom trop long → 422 (aucune écriture)
async def test_items_max_length_guard(authenticated_client):
    limit = get_settings().ITEMS_MAX_NAME_LENGTH
    r = await authenticated_client.post("/api/items", json={"name": "x" * (limit + 1)})
    assert r.status_code == 422
    assert str(limit) in r.json()["detail"]
    r = await authenticated_client.get("/api/items")
    assert r.json() == []


# 3. Cloisonnement owner : bob ne voit ni la liste ni le détail d'alice
async def test_item_owner_cloisonnement(app_with_db, mock_hub_auth):
    from tests.conftest import create_mock_token

    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="alice", app_role="user"
    )
    async with app_with_db.router.lifespan_context(app_with_db):
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db), base_url="http://test",
            headers={"Authorization": "Bearer t"},
        ) as c:
            r = await c.post("/api/items", json={"name": "à alice"})
            assert r.status_code == 201
            item_id = r.json()["id"]
        mock_hub_auth.decode_token.return_value = create_mock_token(
            username="bob", app_role="user"
        )
        async with AsyncClient(
            transport=ASGITransport(app=app_with_db), base_url="http://test",
            headers={"Authorization": "Bearer t2"},
        ) as c:
            r = await c.get("/api/items")
            assert r.status_code == 200
            assert r.json() == []
            r = await c.get(f"/api/items/{item_id}")
            assert r.status_code == 403


# 4. La sonde validation est montée et exige le rôle admin
async def test_validation_router_mounted_and_admin_only(client, authenticated_client, admin_client, mock_hub_auth):
    from tests.conftest import create_mock_token

    r = await client.get("/api/validation/report")
    assert r.status_code == 401  # sans en-tête d'authentification → refusé
    # le mock decode_token est partagé : le rôle se fixe AVANT chaque appel
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="alice", app_role="user"
    )
    r = await authenticated_client.get("/api/validation/report")
    assert r.status_code == 403  # rôle user → refusé (admin requis)
    mock_hub_auth.decode_token.return_value = create_mock_token(
        username="root", app_role="admin"
    )
    r = await admin_client.get("/api/validation/report")
    assert r.status_code == 404  # admin OK — aucun rapport tant que pas de run
