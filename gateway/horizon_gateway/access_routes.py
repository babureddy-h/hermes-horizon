"""Device-facing access endpoints and shared local-peer policy."""

from ipaddress import ip_address
import os

from fastapi import APIRouter, Request

from horizon_gateway.chat import read_object
from horizon_gateway.identity import IdentityStore, error

router = APIRouter(prefix="/v1")

PUBLIC_POSTS = {"/v1/invites/redeem", "/v1/pairing/owner-physical"}
# These recovery paths are intentionally absent. Let routing return 404 even
# during lockout, without exposing a recovery operation or challenge.
ABSENT_RECOVERY_PATHS = {
    "/v1/admin/owner-regenerate",
    "/v1/pairing/owner-remote",
    "/v1/owner/recover",
    "/v1/pairing/owner-physical/challenge",
    "/v1/pairing/owner-pairing/challenge",
    "/v1/pairing/challenge",
    "/v1/owner/regenerate",
}


def is_loopback(host: str) -> bool:
    try:
        address = ip_address(host)
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def local_peer(request: Request) -> bool:
    host = request.client.host if request.client else ""
    if os.environ.get("HORIZON_TEST_HOOKS") == "1":
        host = os.environ.get("HORIZON_TEST_CLIENT_ADDR", host)
    return is_loopback(host)


def store(request: Request) -> IdentityStore:
    identity_store = getattr(request.app.state, "identity_store", None)
    if identity_store is None:
        raise error(401, "unauthorized")
    return identity_store


def owner(request: Request) -> dict:
    identity = request.state.identity
    if identity["role"] != "OWNER":
        raise error(403, "owner_only")
    return identity


@router.post("/invites/redeem", status_code=201)
async def redeem(request: Request) -> dict:
    return store(request).redeem(await read_object(request))


@router.post("/pairing/owner-physical", status_code=201)
async def physical_pairing(request: Request) -> dict:
    if not local_peer(request):
        raise error(403, "physical_required")
    return store(request).pair_owner(await read_object(request))


@router.get("/identity/me")
async def me(request: Request) -> dict:
    return request.state.identity


@router.get("/admin/people")
async def people(request: Request) -> dict:
    owner(request)
    return {"persons": store(request).state()["persons"]}


@router.get("/admin/audit")
async def audit(request: Request) -> dict:
    owner(request)
    return {"entries": store(request).entries()}


@router.post("/admin/kill-switch")
async def kill_switch(request: Request) -> dict:
    return store(request).kill_switch(owner(request)["personId"], request.state.credential)
