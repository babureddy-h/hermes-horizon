"""Mac-local People & Access UI, served independently from the gateway."""

from __future__ import annotations

import argparse
import os
from contextlib import asynccontextmanager
from html import escape

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from horizon_gateway.access_routes import is_loopback, local_peer, store
from horizon_gateway.auth_policy import extract_bearer
from horizon_gateway.chat import read_object, seconds
from horizon_gateway.identity import IdentityStore, error, required


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.identity_store = IdentityStore.from_env()
    if app.state.identity_store is None:
        raise RuntimeError("Configure HORIZON_IDENTITY_DB or HORIZON_GATEWAY_STATE_DIR")
    app.state.challenge = None
    yield


app = FastAPI(title="People & Access", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)


@app.middleware("http")
async def local_owner(request: Request, call_next):
    host = request.url.hostname or ""
    origin = request.headers.get("origin")
    if not local_peer(request) or not (is_loopback(host) or host == "localhost"):
        exc = error(403, "physical_required")
        return JSONResponse({"detail": exc.detail}, exc.status_code)
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        exc = error(403, "physical_required")
        return JSONResponse({"detail": exc.detail}, exc.status_code)
    request.state.actor = "host"
    authorization = request.headers.get("authorization")
    if authorization is not None:
        try:
            identity = store(request).authenticate(extract_bearer(authorization))
            if identity["role"] != "OWNER":
                raise error(403, "owner_only")
        except HTTPException:
            exc = error(403, "owner_only")
            return JSONResponse({"detail": exc.detail}, exc.status_code)
        request.state.actor = identity["personId"]
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/panel/api/state")
async def state(request: Request) -> dict:
    return store(request).state(request.app.state.challenge)


@app.get("/panel/api/audit")
async def audit(request: Request) -> dict:
    return {"entries": store(request).entries()}


@app.post("/panel/api/invites", status_code=201)
async def invite(request: Request) -> dict:
    body = await read_object(request)
    return store(request).issue_invite(required(body, "personLabel"), request.state.actor)


@app.post("/panel/api/invites/{record_id}/revoke")
async def revoke_invite(request: Request, record_id: str) -> dict:
    return store(request).revoke("invite", record_id, request.state.actor)


@app.post("/panel/api/devices/{record_id}/revoke")
async def revoke_device(request: Request, record_id: str) -> dict:
    return store(request).revoke("device", record_id, request.state.actor)


@app.post("/panel/api/persons/{record_id}/revoke")
async def revoke_person(request: Request, record_id: str) -> dict:
    return store(request).revoke("person", record_id, request.state.actor)


@app.post("/panel/api/kill-switch")
async def kill_switch(request: Request) -> dict:
    return store(request).kill_switch(request.state.actor)


@app.post("/panel/api/owner-pairing/challenge", status_code=201)
async def challenge(request: Request) -> dict:
    current = store(request).issue_challenge(
        seconds("HORIZON_PAIRING_CHALLENGE_TTL_SECONDS", 300, float), request.state.actor,
    )
    request.app.state.challenge = current
    return current


def revoke_button(kind: str, record_id: str) -> str:
    return f'<button data-action="{kind}/{escape(record_id, quote=True)}/revoke">Revoke</button>'


@app.get("/panel/", response_class=HTMLResponse)
async def panel(request: Request) -> str:
    data = await state(request)
    people = []
    for person in data["persons"]:
        title = escape(person["displayName"])
        devices = "".join(
            f'<li>{escape(device["name"])} · {device["status"]} '
            f'{revoke_button("devices", device["deviceId"])}</li>'
            for device in person["devices"]
        )
        people.append(f'<li><strong>{title}</strong> · {person["role"]} · {person["status"]} '
                      f'{revoke_button("persons", person["personId"])}<ul>{devices}</ul></li>')
    invites = "".join(
        f'<li>{escape(item["personLabel"])} · {item["status"]} '
        f'{revoke_button("invites", item["inviteId"])}</li>' for item in data["invites"]
    )
    entries = "".join(
        f'<li>{escape(item["ts"])} · {escape(item["action"])} · {escape(item["actor"])}</li>'
        for item in data["audit"]
    )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>People &amp; Access</title>
<style>
body {{max-width: 48rem; margin: 3rem auto; padding: 0 1rem; font: 1rem system-ui; color-scheme: light dark}}
section {{margin-block: 2rem}} li {{margin-block: .5rem}} output {{display: block; overflow-wrap: anywhere}}
</style>
<main>
<h1>People &amp; Access</h1>
<section><h2>People and devices</h2><ul>{"".join(people)}</ul></section>
<section><h2>Invites</h2><form id="invite"><label>Person <input name="personLabel" required></label>
<button>Create invite</button></form><ul>{invites}</ul></section>
<section><h2>Host access</h2><button data-action="owner-pairing/challenge">Create pairing challenge</button>
<button data-action="kill-switch">Lock out all devices</button></section>
<output id="result" aria-live="polite"></output><p><a href="./">Refresh panel</a></p>
<section><h2>Audit</h2><ol>{entries}</ol></section>
</main>
<script>
async function post(action, body = {{}}) {{
    const output = document.querySelector('#result');
    try {{
        const response = await fetch('./api/' + action, {{
            method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(body)
        }});
        const result = await response.json();
        if (!response.ok) {{
            output.textContent = result.detail.message;
        }} else if (result.code) {{
            output.textContent = (result.challengeId ? 'Challenge ' + result.challengeId + ' · ' : '') +
                'Code ' + result.code + ' · Expires ' + new Date(result.expiresAt).toLocaleString();
        }} else {{
            location.reload();
        }}
    }} catch {{
        output.textContent = 'Could not reach the access panel.';
    }}
}}
document.querySelector('#invite').addEventListener('submit', event => {{
    event.preventDefault();
    post('invites', Object.fromEntries(new FormData(event.target)));
}});
document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => {{
    const action = button.dataset.action;
    if (action !== 'kill-switch' || confirm('Lock out every device? Owner pairing at the Mac is required.')) {{
        post(action);
    }}
}}));
</script></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    configured = os.environ.get("HORIZON_PANEL_HOST", args.host)
    if not is_loopback(args.host) or not is_loopback(configured):
        parser.error("The access panel requires a loopback bind address")
    uvicorn.run(app, host=configured, port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
