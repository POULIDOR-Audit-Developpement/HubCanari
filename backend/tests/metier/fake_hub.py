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

    # --- OIDC complet (contrat Hub : cookie de session, code one-shot, secret) ---
    from fastapi import Form, Response
    from fastapi.responses import RedirectResponse
    app.state.oidc_clients = {"*": {"secret": "test-secret"}}  # tout client connu
    app.state.oidc_codes = {}

    @app.post("/api/auth/token")
    async def auth_token(response: Response, grant_type: str = Form("password"),
                         username: str = Form("admin"),
                         password: str = Form("banc-admin-password")):
        response.set_cookie(key="hub_oidc_session", value=f"session::{username}",
                            httponly=True, samesite="lax", path="/")
        return {"access_token": "fake-dashboard-jwt", "token_type": "bearer"}

    @app.get("/oidc/authorize")
    async def oidc_authorize(request: Request, response: Response,
                             response_type: str = "code",
                             client_id: str = "", redirect_uri: str = "",
                             state: str = ""):
        if response_type != "code":
            return Response(status_code=400)
        session = request.cookies.get("hub_oidc_session", "")
        if not session.startswith("session::"):
            return Response(status_code=401)
        code = f"code-{len(app.state.oidc_codes) + 1}"
        app.state.oidc_codes[code] = {"client_id": client_id,
                                      "redirect_uri": redirect_uri}
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(url=f"{redirect_uri}{sep}code={code}&state={state}",
                                status_code=302)

    @app.post("/api/oidc/token")
    async def oidc_token(grant_type: str = Form(...), code: str = Form(""),
                         redirect_uri: str = Form(""), client_id: str = Form(""),
                         client_secret: str = Form("")):
        if client_secret != app.state.oidc_clients["*"]["secret"]:
            return Response(status_code=401, content="invalid_client")
        expected = app.state.oidc_codes.pop(code, None)
        if not expected or expected["redirect_uri"] != redirect_uri:
            return Response(status_code=400, content="invalid_grant")
        return {"access_token": "oidc-access-token", "token_type": "Bearer",
                "expires_in": 300, "refresh_token": "fake-refresh",
                "id_token": "fake-id-token", "scope": "openid profile email"}

    @app.get("/api/oidc/userinfo")
    async def oidc_userinfo(request: Request):
        auth = request.headers.get("authorization", "")
        if auth != "Bearer oidc-access-token":
            return Response(status_code=401, content="invalid_token")
        return {"sub": "user-fake-sub", "preferred_username": "admin",
                "email": "admin@banc.test", "email_verified": True}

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
