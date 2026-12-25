# Batch B005 — Feature F05: Pending Notifications & In-App Prominence

Stories **S24** (pending notifications: immediate post, retraction, follow-up,
resolve) and **S25** (in-app prominence, lock-gated deep link, banner).
Requirements **R-028..R-032**.

This README is the frozen build contract for the pass-1 RED tests added under
`tests/b005/` and `tests/helpers/b005_*.py`.  Read it together with the
approved case list in `tests/approved/sprint5-b005.txt`.

> **Supersedes B003 secret-prompt assertions.** B005 deliberately changes the
> B003 secret-prompt contract: B003 asserted live-only delivery / never
> journaled / no `pendingCount` contribution. B005 decision C1 journals secret
> prompt events (ids/status only), counts open secrets in `pendingCount`, and
> adds `pendingItems`. The B003/B004 suites are **not** re-run for the B005
> gate.

---

## 1. Decisions sealed at Gate 2 (2026-12-25, code 261225-111054 go)

- **D1 gateway authority** — pending state/count comes from the gateway, never
  invented client-side.
- **C1 secret prompts journaled + counted** — open secret prompts contribute to
  `pendingCount` and are journaled with an ids/status-only whitelist (no
  title/description/value/props/user text).
- **D2 all-conversation SSE + snapshot resync** — no per-conversation-only
  SSE, no polling as the sole mechanism, no push relay.
- **D3 device-side WorkManager follow-up** — interval comes from the gateway;
  `followUpFired` flag lives in the **same** SharedPreferences file as the
  interval.
- **D4 single notification identity** — one channel, one notification id,
  count-only copy.
- **D5 count-only notifier API** — fixed templates, `VISIBILITY_PRIVATE`, no
  titles/bodies/other fields.
- **D6 lock-gated deep link** through `LockGate` (no bypass).
- **D7 top-of-ChatScreen banner** — reappears on the next pending transition
  only (new open or resolve), not on conversation switch.
- **Confirmations** — channel importance `DEFAULT`; denied
  `POST_NOTIFICATIONS` re-asked once per launch only on a new pending item;
  **no** network constraint on the follow-up WorkManager request; physical
  device run is a gate/sign-off item for S24-T3 (not a test).
- **Prohibitions** — no DataStore, no AlarmManager/exact alarms/
  `SCHEDULE_EXACT_ALARM`, no `PeriodicWorkRequest`, no `BigTextStyle`/custom
  notification views, no per-item notification ids, no push relay, no new
  permissions (S01 allowlist unchanged; WorkManager `androidx.work` allowed).

---

## 2. Gateway contract (additive to B004)

### Environment

Existing B003/B004 environment:
`HORIZON_GATEWAY_STATE_DIR`, `HORIZON_IDENTITY_DB`, `HORIZON_TEST_HOOKS=1`,
`HORIZON_TEST_CLOCK_FILE`, `HORIZON_AGENT_FIXTURE`, `HORIZON_AGENT_EFFECTS`,
`HORIZON_SECRET_TTL_SECONDS`, `HORIZON_APPROVAL_TTL_SECONDS`,
`HORIZON_SSE_HEARTBEAT_SECONDS`, `HORIZON_GATEWAY_BEARER` (legacy rejected per
B004), **plus**:

- `HORIZON_FOLLOWUP_INTERVAL_SECONDS` — integer seconds, default **180**
  (B005 tests set **10**; default-interval contract test removes the override).

`IdentityStack` already forwards `env_overrides`.

### `pending_count` derivation (D1/C1)

`pending_count` = open surface prompts (`status == "open"` in
`state["prompts"]`) **plus** open secret prompts that have not expired
(`now < deadline`, TTL `HORIZON_SECRET_TTL_SECONDS`). Expired secrets close via
the existing `expire_secrets()` sweep (≤0.5 s) with reason `abandoned` and drop
out of the count.

### Journaled secret events (C1, payload whitelist ids/status only)

- `secret_prompt` and `secret_prompt_closed` are journaled in the event journal
  and replayable over SSE with `id: <cursor>`, **and** still delivered live.
- Envelope: `version:"a2ui_v1"`, `type`, `conversationId`, `promptId`,
  `surfaceId`, `personId`.
- Payload for `secret_prompt` = ids/status only:
  `{"promptId","surfaceId","personId","status":"open"}`.
- Payload for `secret_prompt_closed` = ids + `reason` in
  `{submitted, dismissed, abandoned, session_ended}`.
- MUST NOT carry `title`, `description`, secret value, surface props, or any
  user text.
  (`POST .../secret-prompts/{pid}/response` → `submitted`; `DELETE` →
  `dismissed`; TTL → `abandoned`.)
- No secret content anywhere in journal/state/logs (existing B003 guarantee).

### `GET /v1/conversations` (authenticated, scoped to caller's person)

Keeps `conversations:[{conversationId,title,updatedAt,pendingCount,personId}]`
and **adds** top-level:

- `pendingCount` — int total open pending across all that person's
  conversations (prompts + open secrets).
- `pendingItems` — array of open pending descriptors, ordered **oldest-open
  first** (ascending `openedAt`, tie-break `promptId`). Each entry has at least
  `{conversationId, promptId, kind, revision, openedAt}` where `kind` is the
  prompt componentType (`approval|form|single_select|multi_select|
  clarification|suggestion`) or `"secret"`, `revision` is the int revision
  (surface prompts) or `null` (secrets), `openedAt` is an ISO-8601 timestamp
  string (gateway `now()` format).
- `followUpIntervalSeconds` — number = `HORIZON_FOLLOWUP_INTERVAL_SECONDS`
  (default 180).

### `GET /v1/conversations/{cid}` (and `/sync`) snapshot

Keeps existing fields and **adds**:

- `pendingItems` — same descriptor shape, this cid only, oldest-first.
- `followUpIntervalSeconds`.
- `pendingCount` now includes open secrets.
- `promptStates` stays surface prompts only (**no** secret entries).

### Retraction signals

`prompt_resolved` (existing, journaled) for surface prompts;
`secret_prompt_closed` (now journaled) for secrets. Resolving from any client
drops `pendingCount`/`pendingItems` immediately and journals the event. No new
routes, no gateway-side follow-up timers, no polling endpoints.

---

## 3. Android contract (internal/debug builds, `BuildConfig.SEAM_ENABLED`)

### Frozen constants

| Constant | Value |
| --- | --- |
| Notification channel id | `horizon_pending` |
| Channel name | `Pending items` |
| Channel importance | `NotificationManager.IMPORTANCE_DEFAULT` = `3` |
| Notification id | `1001` (tag `null`) |
| Title | `Horizon` |
| Text (count == 1) | `You have 1 pending item` |
| Text (N >= 2) | `You have N pending items` |
| Visibility | `NotificationCompat.VISIBILITY_PRIVATE` |
| SharedPreferences file | `pending_notifications` (MODE_PRIVATE) |
| Prefs keys | `followup_interval_seconds` (int, gateway value, default 180), `followup_fired_<promptId>` (boolean), `followup_count_<promptId>` (int, absent=0, follow-ups actually executed) |
| WorkManager unique work | `pending_followup_<promptId>` |
| Deep link data URI | `horizon://pending?cid=<cid>&pid=<pid>` (opaque ids only) |
| Banner root content-desc | contains `horizon_pending_banner` + generic count phrase (`You have N pending items?`) |
| Banner dismiss content-desc | `horizon_pending_banner_dismiss` (tappable) |

The channel is created at app startup (before any post); the app owns exactly
**ONE** channel. No `BigTextStyle`, no custom notification views. No prompt
text/title/sender/conversation title ever enters notification chrome or logcat.
Deep link is delivered by the notification `contentIntent` PendingIntent to
`MainActivity`.

### Behaviour

1. **D1/D2 count source** — count comes ONLY from the gateway (list
   `pendingCount`/`pendingItems`, snapshot resync, SSE events `surface_commit`/
   `prompt_resolved`/`secret_prompt`/`secret_prompt_closed`). The app
   subscribes to `/v1/conversations/{cid}/events` for **EVERY** conversation
   of the person (not just the selected one), and resyncs from list+snapshot on
   connect/reconnect/`409 unknown_cursor`. Disconnect never cancels the
   notification on a guess; dedupe by `promptId` (+ revision) so
   reconnect/resync never double-counts. No `PendingItemRegistry` authority, no
   client-side invention.
2. **Post/retract (D4)** — count>0 → post/re-post notification id 1001 with
   current count; count==0 → cancel id 1001. A resolving item re-posts the same
   id with the new count; never stacks. On app launch/unlock after pairing with
   pending items already open, the notification reflects the resynced count.
3. **Follow-up (D3/D4)** — for EACH new open pending item (prompt or secret),
   enqueue ONE `OneTimeWorkRequest` (unique name `pending_followup_<promptId>`,
   `ExistingWorkPolicy.KEEP`) with initial delay = stored interval; **NO**
   network constraint (`NetworkType` not set); never periodic. On fire: re-check
   the item is still open against local derived state/snapshot; if open and
   `followup_fired_<promptId>` is not true → set it true, increment
   `followup_count_<promptId>`, and re-post the SAME notification id 1001 with
   the count re-derived at fire time. Then silence forever for that item (even
   across process death). On `prompt_resolved`/`secret_prompt_closed`: cancel
   the unique work and clear the fired flag; a resolve missed while the app was
   dead is honoured on resync before the deadline (never fires). Survives
   process death: flag and work persist; relaunch reschedules still-open unfired
   items and never double-fires. Interval is never hardcoded: read from
   `followup_interval_seconds` persisted from the gateway value (test config
   10 s).
4. **Permission (C-7)** — API 33+ runtime `POST_NOTIFICATIONS` requested only
   when a NEW pending item arrives and permission is not granted and not yet
   requested this app launch; at most once per launch. Denial: app stays
   functional, no crash, no notification posted, banner still shows the count;
   a later new pending item in the same launch does NOT re-ask; next launch may
   ask once on the next new pending item.
5. **Deep link (D6)** — notification tap launches `MainActivity` with
   `horizon://pending?cid=&pid=` (target = oldest open pending item, i.e.
   `pendingItems[0]`). While locked, `LockGate` shows first (`horizon_locked`;
   no `horizon_chat_screen`/`horizon_surface_*` before auth). After AUTH seam
   success: select the target conversation and show `ChatScreen` scrolled to
   the target surface (`horizon_surface_<sid> open`). On cancel/deny: stay
   locked and clear the pending target (a later ordinary unlock does NOT
   auto-navigate to the item). A tap never resolves/cancels pending or the
   notification.
6. **Banner (D7)** — top of `ChatScreen`, visible when total pending count > 0,
   absent when 0; shows the generic count phrase on phone AND tablet; tapping
   selects the oldest pending conversation. Dismiss
   (`horizon_pending_banner_dismiss`) is ephemeral UI state only: banner hides,
   pending items stay pending in the thread, gateway pendingCount and the
   notification are untouched. After dismiss the banner reappears ONLY on the
   next pending transition (a new item opens or an item resolves), never on
   conversation switch/recomposition; a relaunch shows it again while pending.
7. **Static prohibitions** (enforced by S25-T2 contract in pass 2) — no
   DataStore, no AlarmManager/PeriodicWorkRequest in F05 sources, no
   BigTextStyle/custom view, notifier module never references prompt content
   fields (`surface`, `props`, `sender`, `displayText`, `fallbackText`,
   `promptRevision`, `ask`, `payload`) and accepts a count + target only.

---

## 4. Approved case list (pass 1, frozen)

From `tests/approved/sprint5-b005.txt`:

```
test_S24_T1_pending_item_fires_immediate_notification_under_2s
test_S24_T2_resolved_elsewhere_retracts_notification_promptly
test_S24_T3_single_followup_then_silence_over_3x_interval
test_S24_T4_resolve_before_deadline_cancels_followup
test_S25_T1_rapid_four_items_single_bundled_notification_count_4
test_S25_T2_notification_preview_generic_count_only_no_details
test_S25_T3_tap_while_locked_prompts_biometric_then_deep_links_to_item
test_S25_T4_banner_shows_pending_count_on_phone_and_tablet
test_S25_T5_dismiss_banner_hides_temporarily_pending_intact
```

Pass-1 implements **S24** (`tests/b005/test_s24_notifications.py`):

Primaries:
- `test_S24_T1_pending_item_fires_immediate_notification_under_2s`
- `test_S24_T2_resolved_elsewhere_retracts_notification_promptly`
- `test_S24_T3_single_followup_then_silence_over_3x_interval`
- `test_S24_T4_resolve_before_deadline_cancels_followup`

Contract tests (share the approved prefix with `_contract...`):
- `test_S24_T1_pending_item_fires_immediate_notification_under_2s_contract_channel_default_single`
- `test_S24_T1_pending_item_fires_immediate_notification_under_2s_contract_secret_prompt_counted_and_journaled_whitelist`
- `test_S24_T2_resolved_elsewhere_retracts_notification_promptly_contract_resolve_second_client_and_secret_close_api`
- `test_S24_T2_resolved_elsewhere_retracts_notification_promptly_contract_snapshot_resync_no_double_count`
- `test_S24_T3_single_followup_then_silence_over_3x_interval_contract_interval_from_gateway_default_180`
- `test_S24_T3_single_followup_then_silence_over_3x_interval_contract_process_death_no_double_followup`
- `test_S24_T3_single_followup_then_silence_over_3x_interval_contract_offline_followup_fires_no_network_constraint`
- `test_S24_T4_resolve_before_deadline_cancels_followup_contract_resolve_missed_while_dead_cancels_on_resync`

### Pass-2 case list (added in pass 2, frozen)

`tests/b005/test_s25_bundling_deeplink_banner.py` implements the five approved
S25 cases plus their contract/static tests (every contract name shares the
approved prefix with a `_contract...` suffix):

Primaries:
- `test_S25_T1_rapid_four_items_single_bundled_notification_count_4`
- `test_S25_T2_notification_preview_generic_count_only_no_details`
- `test_S25_T3_tap_while_locked_prompts_biometric_then_deep_links_to_item`
- `test_S25_T4_banner_shows_pending_count_on_phone_and_tablet`
- `test_S25_T5_dismiss_banner_hides_temporarily_pending_intact`

Contract/static tests:
- `test_S25_T1_rapid_four_items_single_bundled_notification_count_4_contract_pending_items_order_and_kinds_api`
- `test_S25_T2_notification_preview_generic_count_only_no_details_contract_notifier_static_count_only_and_prohibitions`
- `test_S25_T3_tap_while_locked_prompts_biometric_then_deep_links_to_item_contract_cancel_biometric_stays_locked_no_autonav`
- `test_S25_T4_banner_shows_pending_count_on_phone_and_tablet_contract_banner_tap_selects_oldest_pending`
- `test_S25_T4_banner_shows_pending_count_on_phone_and_tablet_contract_permission_denied_banner_reask_once_per_launch`

The conftest/helpers expose the tablet fixture, banner helpers, lock gate/deep
link helpers, shade helpers and permission helpers used by pass 2.  Pass-2
additions to the helpers are listed in section 6 below; pass-1 tests and the
frozen S24 behaviour are unchanged.

---

## 5. How to run

Collect-only (no device/gateway required, must report 0 errors, 0 skips):

```bash
.venv/bin/python -m pytest tests/b005 --collect-only -q
```

Run S24:

```bash
.venv/bin/python -m pytest tests/b005/test_s24_notifications.py -q
```

API-only contract cases need only the Python venv + gateway deps + dev TLS
certs. Device cases need the two AVDs and the installed internal/debug APK.

### Environment prerequisites

- Python venv with `fastapi`, `uvicorn`, `httpx`, pytest
  (`.venv/bin/python`).
- Gateway TLS dev cert material: `gateway/certs/dev-cert.pem` and
  `gateway/certs/dev-key.pem` (`bash scripts/gen-dev-cert.sh`).
- `adb` on PATH or `$ANDROID_HOME/platform-tools/adb`.
- Phone AVD running: `emulator -avd horizon_phone_api35` (emulator google_apis
  image; **adb root** must work to read the app's SharedPreferences).
- Tablet AVD running (pass-2 S25-T4 only): `emulator -avd horizon_tablet_api35`
  (conftest identifies it via `adb -s <serial> emu avd name` containing
  `tablet`).
- Internal/debug APK installed on each device:
  `(cd android && ./gradlew :app:assembleInternal) && adb -s <serial> install -r android/app/build/outputs/apk/internal/app-internal.apk`.

No test ever boots an emulator, hits the public network, sends a real message,
or reads/echoes a real secret. Missing prerequisites are hard failures
(`pytest.fail` / `HarnessError`), never skips. The harness never imports
`horizon_gateway` in-process.

---

## 6. B005 test helpers (for the build tool)

### `tests/b005/conftest.py`

- `repo_root`, `phone`, `tablet` (hard-fail with boot hints), `app_session`,
  `pending_factory`, `pending_stack`.
- `pending_factory(fixture=None, env=None)` spawns a `PendingStack` with the
  B005 fixture by default and tracks it for teardown. Default env:
  `HORIZON_FOLLOWUP_INTERVAL_SECONDS=10`, `HORIZON_SSE_HEARTBEAT_SECONDS=0.2`,
  `HORIZON_SECRET_TTL_SECONDS=120`. Pass a key with value `None` to remove a
  default (e.g. `{"HORIZON_FOLLOWUP_INTERVAL_SECONDS": None}` exercises the
  gateway default 180).
- Teardown stops every spawned stack (closing clients/SSE readers) and removes
  `adb reverse` mappings for every stack port on every attached device.

### `tests/helpers/b005_pending.py`

- Fixture builders/constants: `b005_fixture(...)`; default triggers
  `raise_approval_c1` (`p-approval-c1`), `raise_approval_c2`
  (`p-approval-c2`), `raise_form_c1` (`p-form-c1`), `raise_secret_c1`
  (`p-secret-c1`), `raise_t3` (`p-t3`), `raise_t4` (`p-t4`), pass-2
  `raise_s2` (`s2`/`p-s2` approval in any conversation) and `raise_s3`
  (`s3`/`p-s3` approval), `plain_marker` (marker turn `msg-turn-marker` in
  `conv-1` for pass-2 selection assertions); canaries `CANARY-TITLE-...` /
  `CANARY-DETAIL-...`, pass-2 `APPROVAL_FALLBACK_CANARY`
  (`CANARY-FALLBACK-approval`, the approval surfaces' fallback text) and
  `CONV_TITLE_CANARY`. Default conversation ids `conv-1`, `conv-2`, `conv-3`
  (create via API).
- `PendingStack(IdentityStack)` helpers: `create_conversation(token, cid,
  title)`, `create_conversations(token, cids)`, `send_trigger(token, cid, text)`,
  `list_conversations(token)`, `snapshot(token, cid)`,
  `resolve_prompt(token, cid, pid, revision, decision="deny", client=None)`,
  `respond_secret(token, cid, pid, value, client=None)`,
  `dismiss_secret(token, cid, pid, client=None)`, `wait_list(token, predicate,
  timeout)` (predicate takes the response dict), `wait_snapshot(token, cid,
  predicate, timeout)`, `wait_effect(predicate, timeout)` (predicate takes the
  effects list), `open_events(token, cid, after=None)` (`SseReader`),
  `scan_state_for(needle)` (scans state-dir/journal bytes).

### `tests/helpers/b005_notify.py`

- Frozen constants: `APP_CHANNEL_ID="horizon_pending"`,
  `APP_CHANNEL_NAME="Pending items"`, `APP_CHANNEL_IMPORTANCE=3`,
  `APP_NOTIFICATION_ID=1001`, `NOTIFICATION_PREFS_FILE="pending_notifications"`,
  `expected_pending_text(count)`.
- `dumpsys_notification(device) -> str`; `parse_notifications(text,
  package="com.horizon.app") -> list[AppNotification]` (tolerant of API 35
  layouts; fields: `id`, `tag`, `channel_id`, `title`, `text`, `visibility`,
  `private`, `has_content_intent`, `raw`; missing app record = `[]`);
  `app_notifications(device)`, `parse_channels(text, package)` /
  `app_channels(device) -> list[AppChannel]` (`id`, `name`, `importance`,
  `raw`).
- `wait_app_notification(device, predicate, timeout, description)` (predicate
  takes the list of `AppNotification`, poll ~0.1 s, returns the list);
  `wait_no_app_notification(device, timeout)`.
- `read_prefs(device, name="pending_notifications") -> dict` via `adb root`
  (typed int/bool/str; missing file/dir = `{}`); `wait_prefs(device,
  predicate, timeout, ...)`; `ensure_root(device)`.
- `grant_notifications(device)` / `revoke_notifications(device)`.
- `expand_notification_shade(device)`, `collapse_shade(device)`,
  `wait_shade_text(device, needle, timeout)`, `tap_shade_text(device, needle)`.
- `wait_permission_dialog(device, timeout)`,
  `deny_permission_dialog(device)`, `allow_permission_dialog(device)`.
- Pass-2 additions: `assert_no_permission_dialog(device, duration=3.0)`
  (fails if the API 33+ dialog appears during the observation window),
  `clear_logcat(device)`.

### `tests/helpers/b005_ui.py`

- `boot_pending_app(device, repo_root, stack, token, grant=True, clear=True,
  revoke=False)` (roots adbd before `adb reverse`, optional `pm clear`,
  optional notification revoke/grant, lock gate → AUTH seam → PAIR seam →
  `horizon_chat_screen`).
- `relaunch_to_chat(device)`, `relaunch_to_lock_gate(device)`,
  `wait_lock_gate`, `wait_locked_state(device, timeout=8.0)` (polls until
  locked state is observed: app `horizon_locked` marker from
  `com.horizon.app` OR the Android system auth/credential prompt, returning
  that dump's nodes), `wait_chat_screen`,
  `broadcast_auth_result(device, result)`, `assert_locked_no_chat_or_surface`
  (accepts either the app marker or the Android auth prompt, and requires no
  `horizon_chat_screen`, no `horizon_surface_*`, and no composer field/send).
- Banner: `BANNER_DESC="horizon_pending_banner"`,
  `BANNER_DISMISS_DESC="horizon_pending_banner_dismiss"`,
  `has_pending_banner(nodes)`, `banner_nodes`, `banner_dismiss_nodes`,
  `banner_count_matches(nodes, count)`, `wait_pending_banner(device, count,
  timeout)`, `wait_pending_banner_gone`, `tap_pending_banner`,
  `tap_pending_banner_dismiss`.
- Pass-2 banner additions: `banner_desc_matches(nodes, count)` (content-desc
  carries the generic count phrase), `banner_text_matches(nodes, count)`
  (visible text carries the phrase), `wait_pending_banner_strict(device,
  count, timeout)`, `assert_banner_stays_hidden(device, duration=1.0)`.
- Deep link/surface: `pending_deep_link(cid, pid)`,
  `launch_pending_deep_link(device, cid, pid)`, `wait_surface_open(device,
  sid)`, `surface_open_present(nodes, sid)`.
- Pass-2 deep-link/selection additions: `conversation_item_selected(nodes,
  cid)` (selected state of `horizon_conversation_item_<cid>`),
  `selected_conversation(nodes)`, `wait_conversation_selected(device, cid,
  timeout)`, `wait_surface_open_scrolling(device, sid, timeout)` (scrolls the
  chat thread if needed), `wait_deep_link_target(device, cid, sid, timeout)`.
