"""Unit tests for the gateway bearer policy and /v1 guard (fixture tokens only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from horizon_gateway import auth_policy  # noqa: E402
from horizon_gateway.main import app  # noqa: E402

FIXTURE = "gw-fixture-token-not-a-secret"
WRONG = "gw-wrong-token-fixture"


def test_healthz_is_public(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_v1_health_without_header_is_401(client: TestClient) -> None:
    response = client.get("/v1/health")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"]["code"] == "unauthorized"
    assert response.json()["detail"]["message"]


def test_v1_health_wrong_token_is_401_and_not_echoed(client: TestClient) -> None:
    response = client.get("/v1/health", headers={"Authorization": f"Bearer {WRONG}"})
    assert response.status_code == 401
    assert WRONG not in response.text
    assert FIXTURE not in response.text
    assert WRONG not in str(response.headers)


def test_v1_health_correct_token_is_200_without_token_in_body(client: TestClient, device_token: str) -> None:
    response = client.get("/v1/health", headers={"Authorization": f"bearer {device_token}"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "scope": "v1"}
    assert device_token not in response.text


def test_unknown_v1_paths_are_guarded(client: TestClient) -> None:
    for path in ("/v1", "/v1/anything", "/v10"):
        assert client.get(path).status_code == 401


def test_fail_closed_without_identity_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HORIZON_IDENTITY_DB", raising=False)
    monkeypatch.delenv("HORIZON_GATEWAY_STATE_DIR", raising=False)
    monkeypatch.setenv("HORIZON_GATEWAY_BEARER", FIXTURE)
    with TestClient(app) as local:
        assert local.get("/v1/health", headers={"Authorization": f"Bearer {FIXTURE}"}).status_code == 401
        assert local.get("/v1/health", headers={"Authorization": "Bearer "}).status_code == 401
        assert local.get("/healthz").status_code == 200


def test_legacy_bearer_rejected_with_identity_store(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("HORIZON_GATEWAY_BEARER", FIXTURE)
    response = client.get("/v1/health", headers={"Authorization": f"Bearer {FIXTURE}"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"]["code"] == "unauthorized"
    assert FIXTURE not in response.text


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (f"Bearer {FIXTURE}", FIXTURE),
        (f"BEARER {FIXTURE}", FIXTURE),
        (f"bearer   {FIXTURE}  ", FIXTURE),
        (None, None),
        ("", None),
        ("Bearer", None),
        ("Bearer ", None),
        (FIXTURE, None),
        (f"Basic {FIXTURE}", None),
        (f"Token {FIXTURE}", None),
        (f"Bearer {FIXTURE} extra", None),
        (f"Bearer {FIXTURE},", None),
        pytest.param(f"Bearer {FIXTURE}==", f"{FIXTURE}==", id="padded-bearer"),
    ],
)
def test_extract_bearer(header: str | None, expected: str | None) -> None:
    assert auth_policy.extract_bearer(header) == expected
