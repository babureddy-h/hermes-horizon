"""Localhost-only FastAPI gateway stub serving /healthz over HTTPS (127.0.0.1:8643)."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI

GATEWAY_DIR = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
PORT = int(os.environ.get("HORIZON_GATEWAY_PORT", "8643"))
CERT_PATH = os.environ.get("HORIZON_GATEWAY_CERT", "certs/dev-cert.pem")
KEY_PATH = os.environ.get("HORIZON_GATEWAY_KEY", "certs/dev-key.pem")

app = FastAPI(title="Horizon Gateway", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Readiness probe endpoint consumed by local QA verification."""
    return {
        "status": "ok",
        "component": "horizon-gateway",
        "protocol": "a2ui_v1_preview",
    }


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
