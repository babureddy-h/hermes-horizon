# Horizon Gateway (Localhost Stub)

1. Install deps: `.venv/bin/pip install -r gateway/requirements.txt`
2. Generate dev TLS cert: `bash scripts/gen-dev-cert.sh`
3. Run HTTPS server (`127.0.0.1:8643`): `PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.main`
4. Verify healthz: `curl -sk https://127.0.0.1:8643/healthz`

## Bearer authentication (`/v1`)

Every path under `/v1` requires `Authorization: Bearer <token>`; `/healthz` stays public.
The expected token is read **only** from the `HORIZON_GATEWAY_BEARER` environment variable
(set it in your shell before starting the gateway; no default is shipped). If it is unset
or empty the gateway fails closed and denies every `/v1` request.

A missing or wrong token gets `401 {"detail": "unauthorized"}` with `WWW-Authenticate: Bearer`.
The app treats any 401 as a lockout and asks the user to re-enter or clear credentials.
The token is never logged or echoed in responses.

Authenticated probe: `curl -sk -H "Authorization: Bearer $HORIZON_GATEWAY_BEARER" https://127.0.0.1:8643/v1/health`

Tests: `.venv/bin/python -m pytest gateway/unit_tests -q`

## Remote mesh access (default OFF)

The gateway defaults to IPv4 loopback. Set `HORIZON_GATEWAY_BIND_HOST` to a
specific loopback or private LAN address (including IPv6 unique-local addresses)
to select an interface. With the owner's recorded consent and deliberate mesh
configuration, set `HORIZON_MESH_ENABLED=1` and select the private mesh address.
IPv4 CGNAT addresses require this opt-in. Upon opt-out, select the LAN or loopback
address again and restart the gateway.

The Android setting records consent on the owner's device. The owner configures
the Mac separately. Mesh traffic stays between the owner's devices, with zero
public ports and no third-party edge termination. Unspecified, public, and
malformed bind addresses fall back to IPv4 loopback.
