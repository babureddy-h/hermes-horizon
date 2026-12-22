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
