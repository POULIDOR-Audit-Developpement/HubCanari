"""Hub de test ASGI in-process — endpoints réels servis par uvicorn (port éphémère).

Étendu par Task 6 (SSE, messages M2M) ; ici : JWKS (PyJWKClient réel) + OIDC.
"""
import asyncio

import uvicorn
from fastapi import FastAPI


def build_fake_hub_app(jwks: dict) -> FastAPI:
    app = FastAPI()
    app.state.received = []  # payloads POST enregistrés (Task 6)

    @app.get("/api/auth/.well-known/jwks.json")
    async def jwks_endpoint():
        return jwks

    @app.get("/.well-known/openid-configuration")
    async def oidc_discovery():
        return {
            "issuer": "http://test-hub",
            "jwks_uri": "/api/auth/.well-known/jwks.json",
        }

    return app


async def serve_fake_hub(app: FastAPI):
    """Démarre le serveur (bind :0) → (server, task, url). Shutdown : should_exit."""
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error",
                            loop="asyncio", lifespan="on")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, task, f"http://127.0.0.1:{port}"
