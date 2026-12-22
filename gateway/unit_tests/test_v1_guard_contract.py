"""S05/R-003 contract tests for the gateway /v1 bearer guard.

Drives the REAL FastAPI app + middleware (production code path), not mocks.
The guard fails closed unless HORIZON_GATEWAY_BEARER is seeded, so every test
runs against a fixture-seeded environment (fixture token, never a real secret).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from horizon_gateway import auth_policy  # noqa: E402
from horizon_gateway.main import app  # noqa: E402

FIXTURE = "gw-contract-fixture-not-a-secret"


@pytest.fixture(autouse=True)
def seeded_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Seed the fail-closed bearer env var, then expose the real app."""
    monkeypatch.setenv(auth_policy.BEARER_ENV, FIXTURE)
    return TestClient(app)


def test_s05_r003_guard_covers_every_v1_path(seeded_client: TestClient) -> None:
    """Without a bearer header, EVERY /v1* path is rejected — no exceptions."""
    for path in ("/v1", "/v1/health", "/v1/unknown", "/v1/nested/deeper"):
        response = seeded_client.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == {"detail": "unauthorized"}
    # Non-/v1 paths stay public.
    assert seeded_client.get("/healthz").status_code == 200


def test_s05_r003_malformed_authorization_headers_are_rejected(seeded_client: TestClient) -> None:
    """Malformed headers never reach routing; the guard rejects them as 401."""
    bad_headers = [
        {},
        {"Authorization": ""},
        {"Authorization": FIXTURE},  # missing scheme
        {"Authorization": "Basic xyz"},  # wrong scheme
        {"Authorization": "Bearer"},  # no credential
        {"Authorization": "Bearer tok en"},  # extra whitespace segment
        {"Authorization": "Bearer bad/token!"},  # illegal charset
    ]
    for headers in bad_headers:
        response = seeded_client.get("/v1/health", headers=headers)
        assert response.status_code == 401, headers
        assert FIXTURE not in response.text


def test_s05_r003_valid_post_passes_the_guard_to_routing(seeded_client: TestClient) -> None:
    """A valid bearer on an unknown /v1 route reaches routing: 404, never 401."""
    response = seeded_client.post(
        "/v1/echo",
        json={"hello": "world"},
        headers={"Authorization": f"Bearer {FIXTURE}"},
    )
    # The routing table currently exposes only GET /v1/health, so a guarded
    # pass-through lands on FastAPI's 404. The contract under test: the guard
    # must NOT reject a valid token (401) before routing sees the request.
    assert response.status_code == 404
    assert FIXTURE not in response.text


def test_s05_r003_valid_get_returns_body_and_never_echoes_token(seeded_client: TestClient) -> None:
    """Valid GET reaches the route, returns the body, and leaks no token."""
    response = seeded_client.get("/v1/health", headers={"Authorization": f"Bearer {FIXTURE}"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "scope": "v1"}
    assert FIXTURE not in response.text
    assert FIXTURE not in str(response.headers)


def test_s05_r003_wrong_token_is_rejected_and_not_echoed(seeded_client: TestClient) -> None:
    """Wrong token on a routed path: 401 with no token material echoed."""
    wrong = "gw-contract-wrong-fixture"
    response = seeded_client.get("/v1/health", headers={"Authorization": f"Bearer {wrong}"})
    assert response.status_code == 401
    assert wrong not in response.text
    assert wrong not in str(response.headers)
    assert FIXTURE not in response.text