# Batch B004 — Feature F03 (Access Control: Identity, Invites, Panel, Roles)

Frozen QA tests for stories **S19–S23** (per-person/per-device identity,
invite codes, People & Access panel, revocation, kill switch, D6 approvals).
Approved case prefixes live in
[`../approved/sprint4-b004.txt`](../approved/sprint4-b004.txt) (19 lines).

**Pass 1** implements the shared harness plus S19/S20/S21:
`test_s19_invites.py`, `test_s20_accounts.py`,
`test_s21_panel_revocation.py`. **Pass 2** adds `test_s22_kill_switch.py`
(S22-T1..T4) and `test_s23_routing_restrictions.py` (S23-T1..T3); the approved
list, the `IdentityStack` harness (`kill_switch_host()`,
`kill_switch_owner(token)`, `pair_owner()`, `issue_challenge()`,
`pair_owner_physical()`, `gateway_request()`, `spawn_shared_gateway()`,
`HORIZON_TEST_CLIENT_ADDR`, clock helpers) and the UI helpers
(`assert_no_owner_ui`, `lockout_text`, `wait_lockout_screen`, composer helpers,
`has_any_desc`) support them.

## How to run

```bash
.venv/bin/python -m pytest tests/b004 -q
```

Collect-only check (must succeed with 0 errors and 0 skips even without an
emulator or gateway running):

```bash
.venv/bin/python -m pytest tests/b004 --collect-only -q
```

No skips or xfails anywhere: missing implementation or prerequisites are hard
failures (`HarnessError` / `AssertionError` / `pytest.fail`) naming what is
missing. The suite must be RED against baseline
`a250e58` because the identity routes and the panel module do not exist yet,
never because of collection/import errors.

## Environment prerequisites

- Repo `.venv` with `pytest`, `httpx`, `fastapi`, `uvicorn`.
- Gateway app `horizon_gateway.main:app` runnable from `<repo>/gateway` with
  `PYTHONPATH=<repo>/gateway`; dev certs at `gateway/certs/dev-cert.pem` and
  `gateway/certs/dev-key.pem` (`bash scripts/gen-dev-cert.sh`).
- Panel module runnable as `python -m horizon_gateway.access_panel --port
  <free>` from `<repo>/gateway` (same `PYTHONPATH`).
- Android emulator `horizon_phone_api35` online (`adb devices`) with the
  internal/debug APK installed
  (`(cd android && ./gradlew :app:assembleInternal)` then
  `adb -s <serial> install -r android/app/build/outputs/apk/internal/app-internal.apk`).
  Device tests fail hard when no device/APK/tag is present.
- Loopback only (`127.0.0.1`): no internet, no real secrets. Every stack
  generates a fresh random legacy bearer, and all tokens/codes are generated
  at runtime. The test HTTPS client disables certificate verification only for
  the repo self-signed dev cert.

## Harness

- `tests/helpers/b004_identity.py` — `IdentityStack` spawns the real gateway
  (uvicorn subprocess) and the real panel subprocess against a fresh temp dir,
  writes the clock file and offers: `pair_owner()`, `issue_challenge()`,
  `pair_owner_physical()`, `issue_invite()`, `redeem()`, `revoke_device()`,
  `revoke_person()`, `revoke_invite()`, `kill_switch_host()`,
  `kill_switch_owner()`, `panel_state()`, `panel_html()`, `audit_entries()`,
  `set_clock()`, `now()`, `client(token)`, `panel_client(token=None)`,
  `gateway_request()`, `spawn_shared_gateway(env_overrides)` / additional
  gateway handle `AdditionalGateway` (extra loopback gateway process sharing
  the stack's state dir / identity DB, used for `HORIZON_TEST_CLIENT_ADDR`
  remote-peer simulation in S22-T2/T3), `open_sse()` / `sse()`, `effects()`,
  `requests()`, `log_tail()`, `identity_db_bytes()`, `scan_for_plaintext()`,
  `restart_gateway()`, `stop()` (idempotent; stops child gateways too). It
  never imports `horizon_gateway` in-process.
- `tests/helpers/b004_ui.py` — reuses `helpers.b003_ui`; adds
  `boot_identity_app()`, `relaunch_and_auth()`, `wait_identity_tag()`,
  `current_identity()`, `has_any_desc()`, `assert_no_owner_ui()`,
  `assert_no_account_switch()`, `lockout_text()`, `assert_chat_gone()`,
  `wait_lockout_screen()`, composer helpers, and the best-effort PANEL seam
  broadcast.
- `tests/b004/conftest.py` — `repo_root`, `phone` (same hard-fail as B003),
  `identity_factory(fixture=None, env=None)` tracking all stacks for teardown,
  `identity_stack`, `app_session`. Teardown terminates both processes (kill
  after timeout), closes clients, joins SSE readers, and removes every
  `adb reverse` for the stack port.

## Frozen contract summary (D1–D6)

### Decisions

- **D1** — per-person/per-device opaque tokens; shared bearer killed
  immediately. `HORIZON_GATEWAY_BEARER` is rejected with 401 everywhere under
  `/v1` (no bootstrap period). Tokens are returned once, stored server-side
  only as hashes; invite codes stored only as hashes. Raw values never appear
  in the identity DB bytes, audit, `requests.jsonl`, gateway/panel logs or
  panel state/HTML.
- **D2** — per-request token check + SSE drop; human-readable 401 JSON
  `{"detail":{"code","message"}}` with `WWW-Authenticate: Bearer`:
  missing/invalid → `unauthorized`; revoked device → `device_revoked`
  (`"device revoked — reconnect or contact the administrator"`); revoked
  person → `access_revoked` (`"access revoked — contact the administrator"`);
  kill-switch lockout → `host_locked_out` (`"access locked out — owner
  re-pairing required at the Mac"`). Never a bare `"unauthorized"` for
  revoke/lockout.
- **D3** — global-epoch kill switch (invocation from owner phone
  `POST /v1/admin/kill-switch` or host `POST /panel/api/kill-switch`);
  host-only owner-key regeneration via physical pairing.
- **D4** — loopback-only People & Access panel on the Mac.
- **D5** — approvals routed by the conversation's `personId`; conversations
  and SSE strictly scoped by `person_id`.
- **D6** — server-side `ownerOnly` flag; unregistered actions default-deny for
  secondary for `money`/`egress`/`security` actions.

### Environment / process contract

Gateway spawn:

```
python -m uvicorn horizon_gateway.main:app --host 127.0.0.1 --port <free>
  --ssl-certfile <repo>/gateway/certs/dev-cert.pem
  --ssl-keyfile <repo>/gateway/certs/dev-key.pem
```

with `PYTHONPATH=<repo>/gateway`, cwd `<repo>/gateway`, and env:
`HORIZON_GATEWAY_PORT`, `HORIZON_GATEWAY_CERT`, `HORIZON_GATEWAY_KEY`,
`HORIZON_GATEWAY_STATE_DIR=<tmp>/state`, `HORIZON_IDENTITY_DB` (default
`<state_dir>/identity.db`), `HORIZON_AGENT_FIXTURE`, `HORIZON_AGENT_EFFECTS`,
`HORIZON_GATEWAY_BEARER=<random legacy shared token>`,
`HORIZON_TEST_HOOKS=1`, `HORIZON_TEST_CLOCK_FILE=<tmp>/clock.txt` (decimal
epoch-seconds number; used as "now" for invite/challenge expiry),
`HORIZON_PAIRING_CHALLENGE_TTL_SECONDS=300`,
`HORIZON_TEST_CLIENT_ADDR=<ip>` (only with `HORIZON_TEST_HOOKS=1`, simulates
the peer address for remote-client tests), plus optional overrides
`HORIZON_APPROVAL_TTL_SECONDS`, `HORIZON_SECRET_TTL_SECONDS`,
`HORIZON_SSE_HEARTBEAT_SECONDS`.

`GET /healthz` is public. Panel spawn:
`python -m horizon_gateway.access_panel --port <free>` (optional `--host`,
default `127.0.0.1`; honours `HORIZON_PANEL_HOST`), plain HTTP, sharing state
dir / identity DB / test hooks / clock / client-addr env with the gateway.

### Panel routes (Mac-local, D4)

- Loopback only: a non-loopback bind (`--host 0.0.0.0` or
  `HORIZON_PANEL_HOST=0.0.0.0`, any non-loopback) exits non-zero within 10 s
  and never listens. A non-loopback peer (simulated via
  `HORIZON_TEST_CLIENT_ADDR`, e.g. `192.168.1.50`) gets 403 on every `/panel*`
  route.
- Auth: no `Authorization` header from loopback = Mac-local owner UI, allowed.
  `Authorization: Bearer` present: OWNER token allowed; SECONDARY or
  invalid/revoked token → 403. No panel route ever returns raw device tokens.
- `GET /panel/` → 200 `text/html` listing persons (display names), devices
  (names + status) and an audit section (contains "audit", case-insensitive).
- `GET /panel/api/state` → 200 `{persons:[{personId, displayName, role,
  status, devices:[{deviceId, name, status, pairedAt, revokedAt?}]}],
  invites:[{inviteId, personLabel, status, issuedAt, expiresAt, usedAt?,
  revokedAt?}], audit:[{id, ts, actor, action, subject?, detail?}], epoch,
  ownerPairingChallenge:{challengeId, code, expiresAt}|null}`. `role` in
  `OWNER|SECONDARY`, statuses in `active|revoked|used|expired`. Raw invite
  codes and device tokens are NOT in this payload.
- `POST /panel/api/invites` `{personLabel, deviceName?}` → 201 `{inviteId,
  personLabel, code, issuedAt, expiresAt}` (`expiresAt = issuedAt + 3600 s`;
  audit `invite_issued`, no raw code).
- `POST /panel/api/invites/{inviteId}/revoke` → 200 `{inviteId,
  status:"revoked", revokedAt}` (audit `invite_revoked`).
- `POST /panel/api/devices/{deviceId}/revoke` → 200 `{deviceId,
  status:"revoked", revokedAt}` (audit `device_revoked`).
- `POST /panel/api/persons/{personId}/revoke` → 200 `{personId,
  status:"revoked"}`, revokes all that person's devices (audit
  `person_revoked`).
- `POST /panel/api/kill-switch` → 200 `{epoch: <int >= 1>, activatedAt}`
  (audit `kill_switch`).
- `POST /panel/api/owner-pairing/challenge` `{}` → 201 `{challengeId, code,
  expiresAt}` (TTL `HORIZON_PAIRING_CHALLENGE_TTL_SECONDS`; audit
  `owner_pairing_challenge_issued`, no raw code).
- `GET /panel/api/audit` → 200 `{entries:[{id, ts, actor, action, subject?,
  detail?}]}` in ascending id order. No route updates/deletes audit:
  `DELETE/PUT/PATCH` on `/panel/api/audit*` → 404/405.

### Gateway routes

Public (no device bearer; invite code / physical challenge is credential):

- `POST /v1/invites/redeem` `{code, deviceName, deviceId?}` → 201 `{personId,
  role:"SECONDARY", deviceId, deviceName, token}` (audit `invite_redeemed`,
  `device_paired`). Invites never grant OWNER (a `role` field is ignored or
  rejected, never OWNER). Invalid/unknown/used/expired/revoked → 410
  `{detail:{code: invite_invalid|invite_used|invite_expired|invite_revoked,
  message: <plain-language>}}` with messages containing respectively
  `invalid`, `used`, `expired` + tell the user to ask the owner for a new
  code, `revoked`. Valid iff `now < expiresAt` (`issuedAt + 3600`): exact
  `issuedAt+3600` is expired; `+3599` valid; `+3601` expired. Single-use is
  atomic (concurrent double redeem → one 201, one 410). Supplying an existing
  `deviceId` bound to another identity → 409 `device_already_bound`. While
  host locked out → 403 `host_locked_out`.
- `POST /v1/pairing/owner-physical` `{challengeId, code, deviceName,
  deviceId?}`: only loopback + valid/unexpired/unused Mac challenge → 201
  `{personId, role:"OWNER", deviceId, deviceName, token}` (audit
  `owner_paired`; reuses existing OWNER person, e.g. after kill switch).
  Non-loopback → 403 `physical_required`; loopback bad/used challenge → 403
  `challenge_invalid`; expired → 410 `challenge_expired`. Challenge is never
  obtainable/creatable via gateway: `GET/POST` on
  `/v1/pairing/owner-physical/challenge`, `/v1/pairing/owner-pairing/challenge`,
  `POST /v1/pairing/challenge`, `POST /v1/owner/regenerate` → 404 or 405.

Authenticated by device token:

- `GET /v1/identity/me` → 200 `{personId, role, deviceId, displayName}`.
- `GET /v1/conversations`, `POST /v1/conversations`,
  `GET /v1/conversations/{cid}`, messages, events/stream, prompt responses,
  secret prompts, sync — scoped by `personId`; conversations carry `personId`
  stamped at creation, each `promptStates[]` entry includes `personId`; any
  other person's `cid` → 403/404 (never 200/202); SSE delivered only to that
  conversation's person.
- `GET /v1/admin/people` (owner → 200 listing persons/devices/statuses),
  `GET /v1/admin/audit`, `POST /v1/admin/kill-switch` (owner token). SECONDARY
  → 403.
- D6: `ownerOnly: true` prompt config or `actionClass` in
  `money|egress|security` (when unregistered) → SECONDARY approve returns 403
  `owner_only` with zero `protected_action` effects and prompt remains open;
  SECONDARY deny is allowed; OWNER approve runs exactly one protected action;
  class `other` or unset without `ownerOnly` allows SECONDARY approve.
- History at rest: after a turn is stored, a plaintext canary message must not
  appear anywhere under `HORIZON_GATEWAY_STATE_DIR` (including
  `chat.sqlite3`), effects, `requests.jsonl` or logs; a revoked token gets 401
  on every B003 route while the conversation record remains in the store.
- Audit: SQLite table `audit_log` in `HORIZON_IDENTITY_DB` with triggers that
  abort `UPDATE`/`DELETE`; records issuance, redemption, revocation(s), kill
  switch, challenge issuance, owner pairing; no raw tokens/codes.

### Kill switch (D3, pass 2)

Host `POST /panel/api/kill-switch` or owner phone `POST /v1/admin/kill-switch`
increments a persisted global epoch (>=1), writes audit `kill_switch`, and
immediately invalidates every device token including the owner's (all requests
401 `host_locked_out`, open SSE streams close, invite redemption 403
`host_locked_out`, survives restart). SECONDARY kill switch → 403 and does not
trigger. Recovery is host-only physical pairing at the current epoch; old
devices stay locked out; after a new OWNER device exists the host is no longer
locked out.

### Android device contract (internal/debug builds, `BuildConfig.SEAM_ENABLED`)

Flow: `pm clear com.horizon.app` → launch → `horizon_locked` → AUTH
`com.horizon.app.seam.AUTH` `{result:"success"}` → `horizon_unlocked` → `adb
reverse tcp:<gateway port> tcp:<gateway port>` → PAIR
`com.horizon.app.seam.PAIR` `{baseUrl:"https://127.0.0.1:<port>", token}`; the
app verifies the token via `GET /v1/identity/me` and stores the identity.

- Chat identity tags (content-desc substrings): `horizon_identity_<personId>`
  and `horizon_role_owner` (OWNER) / `horizon_role_secondary` (SECONDARY);
  `horizon_chat_screen` stays as in B003.
- Single identity: PAIR with a valid token for a different person is rejected
  — app stays on person A, never shows person B's tag, stays functional, and
  exposes no account-switch UI (`horizon_account_switch`,
  `horizon_switch_account` never appear).
- Honest lockout (D2): any API/SSE 401 with `device_revoked`,
  `access_revoked` or `host_locked_out` replaces chat with a lockout screen:
  node content-desc `horizon_access_revoked`, visible text stating the honest
  reason — "access revoked" for revoked devices; "locked out" + "Mac" for
  kill switch. Chat screen and composer disappear; lockout persists across
  force-stop + relaunch + AUTH. A generic error/retry screen is not enough.
- Secondary restrictions (D6): SECONDARY sessions structurally omit all
  owner/panel/playground controls — no node content-desc containing
  `horizon_owner_`, `horizon_panel`, `horizon_admin`, `horizon_playground`,
  `horizon_people_access`. For `ownerOnly` / money|egress|security approval
  surfaces, SECONDARY renders `horizon_restricted_<surfaceId>` with visible
  text containing "owner-only" (case-insensitive) and zero
  `horizon_approval_<sid>_approve` / `_deny` nodes, with zero
  `protected_action` effects; non-ownerOnly SECONDARY approvals still render
  normal controls.

## Approved case mapping (S19–S23)

- **S19 Invites** (`tests/b004/test_s19_invites.py`)
  - `test_S19_T1_owner_generates_invite_code_audit_recorded` (+ `_contract`)
  - `test_S19_T2_redeem_code_once_second_attempt_410` (+ `_contract`:
    concurrent double redeem, unknown code)
  - `test_S19_T3_expired_invite_rejected_410_plain_language` (+ `_contract`:
    boundary 3599/3600/3601, fresh invite)
  - `test_S19_T4_revoked_invite_rejected_410` (+ `_contract`: stays dead
    after clock advance and restart)
- **S20 Accounts** (`tests/b004/test_s20_accounts.py`)
  - `test_S20_T1_redeem_creates_distinct_secondary_account` (+ `_contract`:
    legacy shared bearer 401 on `/v1/health`, `/v1/conversations`,
    `/v1/identity/me`; invite body `role:"OWNER"` never grants OWNER)
  - `test_S20_T2_two_active_accounts_on_one_device_rejected` (device test)
    (+ `_contract`: `deviceId` rebinding → 409 `device_already_bound`)
  - `test_S20_T3_cross_person_conversation_scoped_403_404` (+ `_contract`:
    secret-prompt endpoints, SSE scoping in both directions, no title/text
    leak)
- **S21 Panel & revocation** (`tests/b004/test_s21_panel_revocation.py`)
  - `test_S21_T1_panel_lists_persons_devices_statuses_audit` (+ `_contract`:
    non-loopback bind refusal, remote peer 403, gateway does not serve panel)
  - `test_S21_T2_secondary_denied_admin_panel_403_no_mobile_panel` (device +
    API) (+ `_contract`: API/panel checks without device)
  - `test_S21_T3_revoked_device_sse_drops_honest_lockout` (device + API)
    (+ `_contract`: person revoke → `access_revoked`, owner unaffected)
  - `test_S21_T4_revoked_history_encrypted_unreadable`
  - `test_S21_T5_audit_log_append_only_trigger`
- **S22 Kill switch** (`tests/b004/test_s22_kill_switch.py`)
  - `test_S22_T1_kill_switch_severs_all_tokens_including_owner` (+ `_contract`:
    owner-phone `POST /v1/admin/kill-switch` locks out the invoker and all
    secondaries; SECONDARY kill switch → 403, epoch unchanged, tokens work)
  - `test_S22_T2_post_kill_switch_lockout_no_remote_recovery` (API + device
    owner lockout `horizon_access_revoked` with "locked out" + "Mac"; invite
    redeem 403 `host_locked_out`; remote peer 403 `physical_required`; no
    remote recovery routes; no remote `owner_paired`)
  - `test_S22_T3_remote_owner_physical_pairing_rejected_403` (+ `_contract`:
    invite body `role:"OWNER"` never mints OWNER; remote valid challenge 403
    `physical_required`; challenge never obtainable via gateway 404/405;
    challenge remains unused)
  - `test_S22_T4_physical_pairing_at_mac_issues_new_owner_old_stays_out`
    (+ `_contract`: new owner token survives gateway restart, old stays 401
    `host_locked_out`; re-pair reuses owner person, TTL 300 s, single-use
    `challenge_invalid`, expired 410 `challenge_expired`, raw challenge code
    never in audit/logs)
- **S23 Routing restrictions** (`tests/b004/test_s23_routing_restrictions.py`)
  - `test_S23_T1_secondary_approval_routes_only_to_secondary` (B SSE gets
    `s-b`/`p-b` with `personId == B`, promptState stamped, cross-person SSE and
    prompt access 403/404, owner SSE receives zero events)
  - `test_S23_T2_owner_approval_routes_only_to_owner` (symmetric owner routing;
    B SSE receives zero events; B access to owner conversation 403/404)
  - `test_S23_T3_secondary_owner_only_action_403_mobile_omits_controls`
    (+ `_contract`: D6 `ownerOnly` approve 403 `owner_only` with zero
    `protected_action` and prompt still open, deny allowed, OWNER approve runs
    exactly one protected action, unregistered `money`/`egress`/`security`
    default-deny, `other` allowed; device secondary shows
    `horizon_restricted_s-money` "owner-only" with zero approve/deny controls
    and no owner/panel/playground UI)

Full 19-line approved mapping matches `tests/approved/sprint4-b004.txt`
(S19-S23, one approved prefix per case; every `_contract` test extends an
approved prefix as `<prefix>_contract`).
