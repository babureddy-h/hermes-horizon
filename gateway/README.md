# Horizon Gateway (Localhost Stub)

1. Install deps: `.venv/bin/pip install -r gateway/requirements.txt`
2. Generate dev TLS cert: `bash scripts/gen-dev-cert.sh`
3. Export `HORIZON_GATEWAY_STATE_DIR` as a private, persistent directory on the Mac.
4. Start HTTPS on `127.0.0.1:8643` with `PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.main`.
5. Start People & Access with `PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.access_panel --port 8644`, using the same state settings.
6. Open `http://127.0.0.1:8644/panel/` on the Mac. Generate an owner pairing challenge there and redeem it from the Mac at `POST /v1/pairing/owner-physical` with `challengeId`, `code`, and `deviceName`. Enter the returned device token in the Android setup screen.

## Device access

`/healthz` is public. Invite redemption and physical owner pairing accept their
respective codes. Other gateway operations under `/v1` require a valid device bearer.
`HORIZON_GATEWAY_BEARER` has been retired.

Create and revoke secondary invites, revoke devices or people, and review the audit
log in the local panel. The kill switch in the panel or `POST /v1/admin/kill-switch`
with an owner bearer locks out every device. Generate a fresh physical pairing
challenge at the Mac to recover access.

The identity database defaults to `identity.db` in the state directory
(`HORIZON_IDENTITY_DB` overrides it). The history encryption key defaults to a
private sibling file named after the state directory with a `.chat.key` suffix
(`HORIZON_CHAT_KEY_FILE` overrides it). Retain the key with any backup of the
conversation database. Legacy conversation records without person ownership
remain encrypted on disk and are inaccessible through the identity-scoped API.

Run gateway checks with `.venv/bin/python -m pytest gateway/unit_tests -q`.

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
