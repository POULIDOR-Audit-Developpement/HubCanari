"""Helper partagé des checks Hub étendus : appel du Hub avec un Bearer
arbitraire (JWT user admin — les endpoints admin/user refusent le token M2M,
contrairement à call_hub_endpoint qui est M2M-only).

Seam de test : chaque check module importe `hub_request` — les tests le
monkeypatchent dans LEUR module.
"""
import time

import httpx
from hub_socle.config import get_settings


async def hub_request(method: str, endpoint: str, token: str,
                      params: dict = None, json_body: dict = None,
                      timeout: float = 15.0) -> tuple[int, object]:
    """`MÉTHODE {hub_api_internal_url}{endpoint}` avec Bearer → (status, json|texte)."""
    url = f"{get_settings().hub_api_internal_url}{endpoint}"
    bare = token[7:].strip() if token.lower().startswith("bearer ") else token
    headers = {"Authorization": f"Bearer {bare}"}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.request(method, url, headers=headers,
                                    params=params, json=json_body)
        try:
            return resp.status_code, resp.json()
        except Exception:
            return resp.status_code, resp.text[:300]


def token_bare(token: str) -> str:
    return token[7:].strip() if token.lower().startswith("bearer ") else token


async def hub_login(username: str, password: str) -> str:
    """JWT user via POST /api/auth/token (grant password)."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{get_settings().hub_api_internal_url}/api/auth/token",
            data={"grant_type": "password", "username": username,
                  "password": password})
        return (resp.json() or {}).get("access_token")
