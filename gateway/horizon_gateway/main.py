"""Private FastAPI gateway over HTTPS (defaults to 127.0.0.1:8643): public /healthz, bearer-guarded /v1."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from horizon_gateway.access_routes import (
    ABSENT_RECOVERY_PATHS, PUBLIC_POSTS, router as access_router, store,
)
from horizon_gateway.auth_policy import extract_bearer
from horizon_gateway.bind_policy import resolve_bind_host
from horizon_gateway.chat import lifespan, router
from horizon_gateway.chat_store import append_request

GATEWAY_DIR = Path(__file__).resolve().parent.parent
# Mesh access defaults OFF. Enabling requires the owner's recorded device consent
# and deliberate network configuration by the owner. The gateway never binds a
# public interface on its own.
HOST = resolve_bind_host(
    os.environ.get("HORIZON_MESH_ENABLED") == "1",
    os.environ.get("HORIZON_GATEWAY_BIND_HOST"),
)
PORT = int(os.environ.get("HORIZON_GATEWAY_PORT", "8643"))
CERT_PATH = os.environ.get("HORIZON_GATEWAY_CERT", "certs/dev-cert.pem")
KEY_PATH = os.environ.get("HORIZON_GATEWAY_KEY", "certs/dev-key.pem")

app = FastAPI(
    title="Horizon Gateway", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)
app.include_router(router)
app.include_router(access_router)
V1_PREFIX = "/v1"


@app.middleware("http")
async def require_bearer_for_v1(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Require a live device identity on protected v1 paths."""
    path = request.url.path
    authorization = request.headers.get("authorization")
    public_post = request.method == "POST" and path in PUBLIC_POSTS
    if path.startswith(V1_PREFIX) and not (
        authorization is None and (public_post or path in ABSENT_RECOVERY_PATHS)
    ):
        try:
            credential = extract_bearer(authorization)
            request.state.identity = store(request).authenticate(credential)
            request.state.credential = credential
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)
    response = await call_next(request)
    if path.startswith(V1_PREFIX):
        response.headers["Cache-Control"] = "no-store"
    chat = getattr(request.app.state, "chat", None)
    if chat is not None and chat.store.directory is not None:
        append_request(chat.store.directory / "requests.jsonl", {
            "method": request.method, "path": request.url.path, "status": response.status_code,
        })
    return response


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Readiness probe endpoint consumed by local QA verification."""
    return {
        "status": "ok",
        "component": "horizon-gateway",
        "protocol": "a2ui_v1_preview",
    }


@app.get("/v1/health")
async def v1_health() -> dict[str, str]:
    """Authenticated probe used by the Android steady-state client."""
    return {"status": "ok", "scope": "v1"}


def _resolve_gateway_path(raw_path: str) -> str:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return str(candidate)
    return str(GATEWAY_DIR / candidate)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        proxy_headers=False,
        ssl_certfile=_resolve_gateway_path(CERT_PATH),
        ssl_keyfile=_resolve_gateway_path(KEY_PATH),
    )
