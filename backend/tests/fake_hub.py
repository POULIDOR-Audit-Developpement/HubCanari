"""Hub de test ASGI in-process — endpoints réels servis par uvicorn (port éphémère).

JWKS (PyJWKClient réel) · OIDC · SSE (/api/events/stream, mode events|silent) ·
POST /api/messages/m2m/send (enregistre headers+payload dans app.state.received).
"""
import asyncio

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse


def build_fake_hub_app(jwks: dict, sse_mode: str = "events") -> FastAPI:
    app = FastAPI()
    app.state.received = []  # payloads POST enregistrés

    @app.get("/api/auth/.well-known/jwks.json")
    async def jwks_endpoint():
        return jwks

    @app.get("/.well-known/openid-configuration")
    async def oidc_discovery():
        return {
            "issuer": "http://test-hub",
            "jwks_uri": "/api/auth/.well-known/jwks.json",
        }

    @app.get("/api/auth/authorize")
    async def authorize():
        from fastapi.responses import RedirectResponse
        return RedirectResponse(url="/login?next=canary", status_code=302)

    @app.get("/oidc/authorize")
    async def oidc_authorize():
        from fastapi.responses import RedirectResponse
        return RedirectResponse(url="/login?callback=resume", status_code=302)

    @app.get("/api/events/stream")
    async def events_stream():
        if sse_mode == "silent":
            async def silent():
                await asyncio.sleep(3600)
                yield ""
            return StreamingResponse(silent(), media_type="text/event-stream")

        async def gen():
            yield "event: heartbeat\ndata: {}\n\n"
            yield 'event: user_message\ndata: {"title": "canary"}\n\n'
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    @app.post("/api/messages/m2m/send")
    async def m2m_send(request: Request):
        app.state.received.append({
            "authorization": request.headers.get("authorization", ""),
            "x_slug": request.headers.get("x-slug", ""),
            "payload": await request.json(),
        })
        return {"sent": 1, "message_ids": [1], "sender_app": "canary-socle"}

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
