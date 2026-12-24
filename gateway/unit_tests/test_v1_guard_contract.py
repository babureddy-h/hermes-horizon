"""Exercise the real gateway middleware under the device-token contract."""

from fastapi.testclient import TestClient

FIXTURE = "gw-contract-fixture-not-a-secret"


def test_s05_r003_guard_covers_every_v1_path(client: TestClient) -> None:
    """Without a bearer header, EVERY /v1* path is rejected — no exceptions."""
    for path in ("/v1", "/v1/health", "/v1/unknown", "/v1/nested/deeper"):
        response = client.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json()["detail"]["code"] == "unauthorized"
        assert response.json()["detail"]["message"]
    # Non-/v1 paths stay public.
    assert client.get("/healthz").status_code == 200


def test_s05_r003_malformed_authorization_headers_are_rejected(client: TestClient) -> None:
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
        response = client.get("/v1/health", headers=headers)
        assert response.status_code == 401, headers
        assert FIXTURE not in response.text


def test_s05_r003_valid_post_passes_the_guard_to_routing(client: TestClient, device_token: str) -> None:
    """A valid bearer on an unknown /v1 route reaches routing: 404, never 401."""
    response = client.post(
        "/v1/echo",
        json={"hello": "world"},
        headers={"Authorization": f"Bearer {device_token}"},
    )
    # The routing table currently exposes only GET /v1/health, so a guarded
    # pass-through lands on FastAPI's 404. The contract under test: the guard
    # must NOT reject a valid token (401) before routing sees the request.
    assert response.status_code == 404
    assert device_token not in response.text


def test_s05_r003_valid_get_returns_body_and_never_echoes_token(client: TestClient, device_token: str) -> None:
    """Valid GET reaches the route, returns the body, and leaks no token."""
    response = client.get("/v1/health", headers={"Authorization": f"Bearer {device_token}"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "scope": "v1"}
    assert device_token not in response.text
    assert device_token not in str(response.headers)


def test_s05_r003_wrong_token_is_rejected_and_not_echoed(client: TestClient) -> None:
    """Wrong token on a routed path: 401 with no token material echoed."""
    wrong = "gw-contract-wrong-fixture"
    response = client.get("/v1/health", headers={"Authorization": f"Bearer {wrong}"})
    assert response.status_code == 401
    assert wrong not in response.text
    assert wrong not in str(response.headers)
    assert FIXTURE not in response.text