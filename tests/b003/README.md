# Batch B003 — Feature F02 (Rich Streaming A2UI Chat & Interactive Prompts)

Frozen QA tests for stories **S11–S18** (requirements R-009..R-017). Pass 1
wrote the shared harness plus S11/S12/S13/S14; **pass 2 added S15–S18**
(`test_s15_approvals.py`, `test_s16_secrets.py`, `test_s17_fallback.py`,
`test_s18_resilience.py`). Approved case prefixes live in
[`../approved/sprint3-b003.txt`](../approved/sprint3-b003.txt) (36 lines).

## How to run

```bash
.venv/bin/python -m pytest tests/b003 -q
```

Collect-only check:

```bash
.venv/bin/python -m pytest tests/b003/test_s11_streaming.py \
  tests/b003/test_s12_forms.py tests/b003/test_s13_choices.py \
  tests/b003/test_s14_suggestions.py tests/b003/test_s15_approvals.py \
  tests/b003/test_s16_secrets.py tests/b003/test_s17_fallback.py \
  tests/b003/test_s18_resilience.py --collect-only -q
```

No `pytest.skip` / `pytest.xfail`: missing prerequisites are hard failures
(`HarnessError` / `pytest.fail`) naming what is missing and the command that
provides it.

## Environment prerequisites

- Repo `.venv` with `pytest`, `httpx`, `fastapi`, `uvicorn`, `PIL`.
- Gateway app `horizon_gateway.main:app` runnable from `<repo>/gateway` with
  `PYTHONPATH=<repo>/gateway`; dev certs at `gateway/certs/dev-cert.pem` and
  `gateway/certs/dev-key.pem` (`bash scripts/gen-dev-cert.sh`).
- Android emulator `horizon_phone_api35` online (`adb devices`) with the
  internal/debug APK installed (`(cd android && ./gradlew :app:assembleInternal)`
  then `adb -s <serial> install -r android/app/build/outputs/apk/internal/app-internal.apk`).
- Loopback only (`127.0.0.1`): no internet, no real secrets. Each gateway gets
  a runtime random bearer; the test HTTPS client disables certificate
  verification only for the self-signed dev cert.

## Gateway contract (frozen)

Spawned as:

```
python -m uvicorn horizon_gateway.main:app --host 127.0.0.1 --port <free>
  --ssl-certfile <cert> --ssl-keyfile <key>
```

Frozen env vars: `HORIZON_GATEWAY_BEARER`, `HORIZON_GATEWAY_PORT`,
`HORIZON_GATEWAY_CERT`, `HORIZON_GATEWAY_KEY`, `HORIZON_GATEWAY_STATE_DIR`,
`HORIZON_AGENT_FIXTURE`, `HORIZON_AGENT_EFFECTS`,
`HORIZON_APPROVAL_TTL_SECONDS` (default 900),
`HORIZON_SECRET_TTL_SECONDS` (default 120),
`HORIZON_SSE_HEARTBEAT_SECONDS` (default 15; tests may set 0.2).

Routes under `/v1` require bearer auth (401 `{"detail":"unauthorized"}` +
`WWW-Authenticate: Bearer`; token never echoed/logged):

1. `POST /v1/conversations/{cid}/messages` — body
   `{"clientMsgId","text","queuedAt"}`; `Idempotency-Key` header must equal body
   `clientMsgId`; 202 `{"accepted":true,"conversationId","inputId","turnId"}`;
   idempotent replay returns original receipt; same key + different payload →
   409 `idempotency_conflict`; mismatch header/body → 400 `bad_request`.
2. `GET /v1/conversations/{cid}` — snapshot with `entries` (message/surface),
   `promptStates`, `activeTurns`, `eventWatermark`, `pendingCount`; unknown
   conversation → 404 `not_found`.
3. `GET /v1/conversations` — `{"conversations":[{conversationId,title,updatedAt,pendingCount}]}`.
4. `GET /v1/conversations/{cid}/events?after=<cursor>` — `text/event-stream`
   replay then live; unknown cursor → 409 JSON `{"detail":{"code":"unknown_cursor","resyncRequired":true}}`.
   Replayable events: `text_delta`, `surface_begin`, `surface_part`,
   `surface_commit`, `prompt_resolved`, `turn_complete`, `turn_error`; envelope
   `{"version":"a2ui_v1","type",...,"payload":{...}}`; replayable records carry
   `id: <cursor>`; heartbeats `:hb\n\n`. Live-only (no `id:`): `secret_prompt`,
   `secret_prompt_closed`.
5. `POST /v1/conversations/{cid}/prompts/{pid}/responses` — body
   `{"clientMsgId","promptRevision","answer"}`; answer kinds `form`, `choice`,
   `suggestion`, `decision`; validation errors → 400/422
   `{"detail":{"code":"invalid_answer","fieldErrors":{...}}}`; success → 200
   settled settlement + `followUpTurnId`; conflicts → 409
   `stale_revision|settled|unrelated|prompt_conflict`; idempotent replay/same
   key conflict as above.
6. Secret prompts: one-use `POST .../secret-prompts/{pid}/response` and
   idempotent `DELETE .../secret-prompts/{pid}`; closed/expired/abandoned
   challenges → 409/410 `challenge_unavailable`.

### Fixture agent (`HORIZON_AGENT_FIXTURE`)

JSON with `version: 1`, `conversations`, `turns` (`triggerText`, optional
`conversationId`, `turnId`, `messageId`, `events`), and `prompts` map (`kind`, `revision`, optional
`gatedActions`; secret challenges use `{"kind": "secret", "revision": 1}`).
Events: `text_delta`, `barrier`
(`<state_dir>/barriers/<name>.reached` then poll for `.release` 50 ms, max
120 s), `surface_begin`, `surface_part`, `surface_commit`,
`secret_prompt` (`{"type":"secret_prompt","promptId","surfaceId","title","description"}`;
live-only SSE, never journaled, no snapshot `promptStates`/`entries`, no
`pendingCount` contribution), `turn_complete`. Live-only secret events also
include `secret_prompt_closed` (reason `submitted|dismissed|abandoned|session_ended`).
Unmatched messages get a deterministic echo turn (one `text_delta` with the
message text, then `turn_complete`). Surface object:
`{"surfaceId","revision","componentType","props","fallbackText","promptId"}`.

Secret responses: one-use `POST .../secret-prompts/{pid}/response` body
`{"clientMsgId","value"}` (no `Idempotency-Key`) → 200
`{"promptId","status":"accepted"}`; idempotent `DELETE
.../secret-prompts/{pid}`; closed/expired/abandoned challenges reject any later
response with 409/410 `challenge_unavailable`. Accepted secrets append one
`secret_received` effect line carrying only `sha256` of the value; no
`prompt_response` effect and no message/outbox POST. Secret values never appear
in state files, snapshots, replay streams, request log, effects log, gateway
log or error messages.

Effects log (`HORIZON_AGENT_EFFECTS`, JSON Lines): `turn_started`,
`prompt_response`, `protected_action`, `secret_received`.
Request log: `<state_dir>/requests.jsonl` lines `{"method","path","status"}`
(no headers/bodies/secrets). State under `HORIZON_GATEWAY_STATE_DIR` survives
restart; unfinished turns resume without re-executing accepted inputs/effects.

## Android seams and semantics tags

Internal/debug only (guarded by `BuildConfig.SEAM_ENABLED`):

- AUTH `com.horizon.app.seam.AUTH` extra `result=success` → unlocked.
- PAIR `com.horizon.app.seam.PAIR` extras `baseUrl`, `token` → verified
  pairing (session PAIRED). App trusts the repo dev cert for loopback HTTPS in
  internal/debug builds.
- PLAYGROUND `com.horizon.app.seam.PLAYGROUND` extra `payload` (surface JSON)
  → owner-only test-corner playground using the same validator/renderer.

Device flow: `pm clear` → launch → `horizon_locked` → AUTH → `horizon_unlocked`
→ PAIR → chat `horizon_chat_screen`. Cold start: launch → AUTH → chat
(pairing persists; offline cold start still reaches chat with cached
conversation list/history and pending-unavailable state). Fresh pairing default
conversation is `conv-1`. On connect/unlock app fetches conversation list,
snapshot and follows SSE; list refreshes on unlock/resume and turn completion.

Semantics tags (contentDescription substring match; layout order = node order):

- Chat: `horizon_chat_screen`, `horizon_conversation_list`,
  `horizon_conversation_item_<cid>`, `horizon_pending_count_<cid>` (text int),
  `horizon_pending_unavailable_<cid>` (text exactly
  `pending status unavailable until sync`), `horizon_chat_thread`,
  `horizon_message_<messageId>`, `horizon_chat_streaming`,
  `horizon_retry_button`, composer `horizon_composer_field`,
  `horizon_composer_send`.
- Surface: `horizon_surface_<sid> open|submitting|settled|expired`; staged
  (pre-commit) surfaces have no nodes.
- Form: `horizon_form_<sid>_field_<fid>`, `horizon_form_<sid>_error_<fid>`,
  `horizon_form_<sid>_send` (disabled semantics when invalid).
- Choice/clarification: `horizon_choice_<sid>_option_<oid>` or
  `horizon_clarify_<sid>_option_<oid>` (selected state), trailing
  `_option_other` (layout-last), `horizon_choice_<sid>_other_field` /
  `horizon_clarify_<sid>_other_field`, `horizon_choice_<sid>_send` /
  `horizon_clarify_<sid>_send`.
- Suggestions: `horizon_suggestions_<sid>`,
  `horizon_suggestion_<sid>_<suggestionId>` (tap submits),
  trailing `horizon_suggestion_<sid>_other` (layout-last),
  `horizon_suggestions_<sid>_other_field`, `horizon_suggestions_<sid>_send`.
- Approval (binary): `horizon_approval_<sid>_approve`, `_deny`; no Other and
  no edittext.
- Secret: `horizon_secret_<sid>_field` (masked), `_submit`, `_dismiss`.
- Fallback: `horizon_fallback_<sid>` shows the surface's own `fallbackText`
  with no interactive controls; old fixed note must not appear.
- Playground: `horizon_playground_screen`; same surface/fallback tags.
- Settled: `horizon_surface_<sid> settled` read-only plain text; no editable
  fields or action controls.

## Frozen deltas vs issue text

- **S12-T2**: Send stays disabled until the form is valid; an invalid field
  shows its inline validation error and Send cannot be triggered; zero
  requests.
- **S15-T1/T4**: approval cards are binary Approve/Deny only (no
  `Other`); pending approvals auto-deny after 15 minutes (D3 expiry is covered
  by `test_S15_T5_approval_auto_denies_after_expiry` using the
  `HORIZON_APPROVAL_TTL_SECONDS=2` override and asserting status `expired`);
  clarification cards support supplied options plus typed `Other`.
- **S17-T1/T2/T3**: unknown/malformed surfaces fall back to the
  surface's own `fallbackText` as plain text; the fixed "can't display yet"
  note is dropped.
- **D2**: conversation list / switching / per-conversation pending count are
  folded into S11 as cases S11-T5 and S11-T6.
- **D3**: single-select `Other` replaces the named pick (tapping Other unchecks
  the named option and only the typed text is sent); multi-select `Other`
  accompanies picks; composer text is always a normal message (never answers a
  pending prompt).
- **D4** (queued-answer failure-card UI): deferred to Step 3.3 non-frozen
  coverage; gateway rejection semantics are covered by
  `test_S18_T4_retry_recovers_without_duplication_queue_contract`.
- **D5**: SSE heartbeat default 15 s, read-idle 45 s (not asserted directly
  beyond the heartbeat override), surface size 64 KiB (later pass).

## S15–S18 case list (pass 2)

- **S15 Approvals/clarification** (`test_s15_approvals.py`):
  `test_S15_T1_approval_card_binary_approve_deny_no_other`,
  `test_S15_T2_approve_posts_decision_settles_card` (+ `_gating_contract`,
  `_concurrency_contract`),
  `test_S15_T3_pending_survives_kill_and_relaunch` (+ `_contract`),
  `test_S15_T4_clarification_other_posts_and_clears_pending` (+ `_contract`),
  `test_S15_T5_approval_auto_denies_after_expiry`.
- **S16 Secrets** (`test_s16_secrets.py`):
  `test_S16_T1_secret_card_masked_input_no_plaintext`,
  `test_S16_T2_secret_submit_once_over_https_clears_ui` (+ `_contract`),
  `test_S16_T3_no_secret_plaintext_logcat_datadir_state`,
  `test_S16_T4_dismiss_or_kill_drops_never_queued` (+ `_contract`).
- **S17 Fallback** (`test_s17_fallback.py`):
  `test_S17_T1_unknown_component_fallback_own_text` (+
  `test_S17_T1_playground_parity_unknown_component`),
  `test_S17_T2_malformed_known_component_fallback_own_text` (+
  `test_S17_T2_playground_parity_malformed_known_component`),
  `test_S17_T3_mixed_valid_and_unknown_same_turn` (+
  `test_S17_T3_playground_parity_valid_and_unknown_ordering`).
- **S18 Resilience** (`test_s18_resilience.py`):
  `test_S18_T1_network_cut_after_text_partial_readable`,
  `test_S18_T2_network_cut_mid_surface_no_torn_card_retry`,
  `test_S18_T3_settled_and_pending_cards_survive_drop`,
  `test_S18_T4_retry_recovers_without_duplication` (+ `_replay_contract`,
  `_queue_contract`).

Device-side secrets checks use `root_scan(device, needle, paths=...)` (adb root
once; grep app data dirs) and `logcat_dump(device)` from `b003_ui.py` with
token-safe `[A-Za-z0-9_]+` canaries.

## Harness modules

- `tests/helpers/b003_fixtures.py` — event/surface/turn/fixture builders.
- `tests/helpers/b003_gateway.py` — `FixtureGateway`, `make_gateway`,
  `free_port`, HTTPS/SSE helpers, effects/requests/barriers.
- `tests/helpers/b003_ui.py` — `UiNode`, `parse_nodes`, `dump_nodes`,
  `wait_nodes/desc/text`, `tap_desc`, `type_into`, `clear_and_type`,
  `broadcast_seam`, `AppSession`, `root_scan`, `logcat_dump`, `app_alive`.
- `tests/b003/conftest.py` — `repo_root`, `phone`, `gateway_factory`, `app`,
  `wait_healthz`.
