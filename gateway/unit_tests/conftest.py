"""Provision an owner through the same store used by the gateway and panel."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from horizon_gateway.identity import IdentityStore  # noqa: E402
from horizon_gateway.main import app  # noqa: E402

LEGACY_FIXTURE = "gw-retired-shared-bearer-fixture"


@pytest.fixture
def device_token(tmp_path, monkeypatch):
    path = tmp_path / "identity.db"
    monkeypatch.setenv("HORIZON_IDENTITY_DB", str(path))
    monkeypatch.setenv("HORIZON_GATEWAY_BEARER", LEGACY_FIXTURE)
    store = IdentityStore(path)
    challenge = store.issue_challenge(300, "host")
    return store.pair_owner(challenge | {"deviceName": "Owner test device"})["token"]


@pytest.fixture
def client(device_token):
    with TestClient(app) as test_client:
        yield test_client
