"""Localhost-only FastAPI gateway stub over HTTPS (127.0.0.1:8643): public /healthz, bearer-guarded /v1."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from horizon_gateway.auth_policy import expected_token, extract_bearer, is_authorized

GATEWAY_DIR = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
PORT = int(os.environ.get("HORIZON_GATEWAY_PORT", "8643"))
CERT_PATH = os.environ.get("HORIZON_GATEWAY_CERT", "certs/dev-cert.pem")
KEY_PATH = os.environ.get("HORIZON_GATEWAY_KEY", "certs/dev-key.pem")

app = FastAPI(title="Horizon Gateway", docs_url=None, redoc_url=None, openapi_url=None)
V1_PREFIX = "/v1"


@app.middleware("http")
async def require_bearer_for_v1(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Guard every /v1 path; fails closed when HORIZON_GATEWAY_BEARER is unset."""
    path = request.url.path
    if path == V1_PREFIX or path.startswith(V1_PREFIX + "/"):
        provided = extract_bearer(request.headers.get("authorization"))
        if not is_authorized(provided, expected_token()):
            return JSONResponse(
                {"detail": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
    return await call_next(request)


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
        ssl_certfile=_resolve_gateway_path(CERT_PATH),
        ssl_keyfile=_resolve_gateway_path(KEY_PATH),
    )
