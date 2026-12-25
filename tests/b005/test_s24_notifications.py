"""S24 — pending notifications: immediate post, retraction, follow-up, resolve.

All S24 pass-1 cases + contract tests for Batch B005 / F05.  Device cases
assert the frozen B005 gateway contract early so the baseline (pre-build) fails
fast; API-only contract cases never require a device.
"""

from __future__ import annotations

import json
import time

from helpers.b004_identity import parse_ts
from helpers.b005_notify import (
    APP_CHANNEL_ID,
    APP_CHANNEL_IMPORTANCE,
    APP_CHANNEL_NAME,
    APP_NOTIFICATION_ID,
    app_channels,
    app_notifications,
    dumpsys_notification,
    parse_channels,
    read_prefs,
    wait_app_notification,
    wait_no_app_notification,
    wait_prefs,
    expected_pending_text,
)
from helpers.b005_pending import (
    SECRET_DETAIL_CANARY,
    SECRET_TITLE_CANARY,
    TRIGGER_APPROVAL_C1,
    TRIGGER_APPROVAL_C2,
    TRIGGER_SECRET_C1,
    TRIGGER_T3,
    TRIGGER_T4,
)
from helpers.b005_ui import boot_pending_app, relaunch_to_chat

# ---------------------------------------------------------------------------
# Frozen contract assertions / shared helpers
# ---------------------------------------------------------------------------

PENDING_ITEM_KEYS = (
    "conversationId",
    "promptId",
    "kind",
    "revision",
    "openedAt",
)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_list_contract(body, label: str = "B005") -> None:
    assert isinstance(body, dict), (
        f"{label}: GET /v1/conversations returned non-object: {body!r}"
    )
    for key in ("pendingCount", "pendingItems", "followUpIntervalSeconds"):
        assert key in body, (
            f"{label}: GET /v1/conversations missing top-level {key!r} "
            f"(B005 additive contract); keys={sorted(body)}"
        )
    assert _is_int(body["pendingCount"]), (
        f"{label}: pendingCount must be int, got {body['pendingCount']!r}"
    )
    assert isinstance(body["pendingItems"], list), (
        f"{label}: pendingItems must be a list, got {body['pendingItems']!r}"
    )
    assert _is_number(body["followUpIntervalSeconds"]), (
        f"{label}: followUpIntervalSeconds must be a number, got "
        f"{body['followUpIntervalSeconds']!r}"
    )
    conversations = body.get("conversations")
    assert isinstance(conversations, list), (
        f"{label}: conversations must be a list, got {conversations!r}"
    )
    for conv in conversations:
        assert isinstance(conv, dict), f"{label}: conversation entry not object: {conv!r}"
        for key in (
            "conversationId",
            "title",
            "updatedAt",
            "pendingCount",
            "personId",
        ):
            assert key in conv, (
                f"{label}: conversation summary missing {key!r}: {conv!r}"
            )
        assert _is_int(conv["pendingCount"]), (
            f"{label}: conversation pendingCount must be int: {conv!r}"
        )


def _require_snapshot_contract(snapshot, label: str = "B005") -> None:
    assert isinstance(snapshot, dict), (
        f"{label}: snapshot returned non-object: {snapshot!r}"
    )
    for key in (
        "pendingCount",
        "pendingItems",
        "followUpIntervalSeconds",
        "promptStates",
    ):
        assert key in snapshot, (
            f"{label}: snapshot missing {key!r} (B005 additive contract); "
            f"keys={sorted(snapshot)}"
        )
    assert _is_int(snapshot["pendingCount"]), (
        f"{label}: snapshot pendingCount must be int: {snapshot!r}"
    )
    assert isinstance(snapshot["pendingItems"], list), (
        f"{label}: snapshot pendingItems must be a list: {snapshot!r}"
    )
    assert _is_number(snapshot["followUpIntervalSeconds"]), (
        f"{label}: snapshot followUpIntervalSeconds must be a number: "
        f"{snapshot['followUpIntervalSeconds']!r}"
    )
    assert isinstance(snapshot["promptStates"], list), (
        f"{label}: snapshot promptStates must be a list: {snapshot!r}"
    )


def _require_pending_item_fields(item, label: str = "B005") -> None:
    assert isinstance(item, dict), f"{label}: pending item not object: {item!r}"
    for key in PENDING_ITEM_KEYS:
        assert key in item, (
            f"{label}: pendingItem missing {key!r}: {item!r}"
        )
    assert isinstance(item["conversationId"], str) and item["conversationId"], item
    assert isinstance(item["promptId"], str) and item["promptId"], item
    assert isinstance(item["kind"], str) and item["kind"], item
    assert item["revision"] is None or _is_int(item["revision"]), item
    assert isinstance(item["openedAt"], str) and item["openedAt"], item
    parse_ts(item["openedAt"])  # must be a valid timestamp


def _require_single_notification(phone, text: str, label: str):
    ns = app_notifications(phone)
    assert len(ns) == 1, (
        f"{label}: expected exactly one app notification, got {len(ns)}: {ns!r}"
    )
    notif = ns[0]
    assert notif.id == APP_NOTIFICATION_ID, (
        f"{label}: notification id must be {APP_NOTIFICATION_ID}, got {notif.id!r}"
    )
    assert notif.tag is None, (
        f"{label}: notification tag must be null, got {notif.tag!r}"
    )
    assert notif.channel_id == APP_CHANNEL_ID, (
        f"{label}: channel must be {APP_CHANNEL_ID!r}, got {notif.channel_id!r}"
    )
    assert notif.title == "Horizon", (
        f"{label}: title must be 'Horizon', got {notif.title!r}"
    )
    assert notif.text == text, (
        f"{label}: text must be {text!r}, got {notif.text!r}"
    )
    assert notif.private is True, (
        f"{label}: visibility must be VISIBILITY_PRIVATE, got "
        f"{notif.visibility!r} (raw: {notif.raw[:400]!r})"
    )
    return notif


def _wait_single_count(phone, count: int, timeout: float = 10.0, label: str = "B005"):
    expected = expected_pending_text(count)
    ns = wait_app_notification(
        phone,
        lambda recs: (
            len(recs) == 1
            and recs[0].id == APP_NOTIFICATION_ID
            and recs[0].text == expected
        ),
        timeout=timeout,
        description=f"single app notification {expected!r}",
    )
    notif = ns[0]
    assert notif.channel_id == APP_CHANNEL_ID, (
        f"{label}: channel must be {APP_CHANNEL_ID!r}, got {notif.channel_id!r}"
    )
    assert notif.title == "Horizon", (
        f"{label}: title must be 'Horizon', got {notif.title!r}"
    )
    assert notif.private is True, (
        f"{label}: visibility must be PRIVATE, got {notif.visibility!r}"
    )
    assert notif.tag is None, f"{label}: tag must be null, got {notif.tag!r}"
    return notif


def _record_prompt_id(record: dict):
    data = record.get("data")
    if not isinstance(data, dict):
        return None
    payload = data.get("payload")
    if isinstance(payload, dict) and payload.get("promptId") is not None:
        return payload.get("promptId")
    return data.get("promptId")


def _assert_no_secret_content(record: dict, label: str) -> None:
    blob = json.dumps(record.get("data"), ensure_ascii=False)
    raw = record.get("raw") or ""
    for canary in (SECRET_TITLE_CANARY, SECRET_DETAIL_CANARY):
        assert canary not in blob, (
            f"{label}: secret canary {canary!r} present in event JSON: {blob[:800]}"
        )
        assert canary not in raw, (
            f"{label}: secret canary {canary!r} present in raw SSE record: {raw[:800]}"
        )
    data = record.get("data") or {}
    payload = data.get("payload") or {}
    for forbidden in ("title", "description"):
        assert forbidden not in data, (
            f"{label}: forbidden {forbidden!r} key in event envelope: {data!r}"
        )
        assert forbidden not in payload, (
            f"{label}: forbidden {forbidden!r} key in event payload: {payload!r}"
        )


def _assert_secret_prompt_event(record: dict, person_id: str) -> None:
    label = "S24-T1 secret_prompt"
    data = record.get("data")
    assert isinstance(data, dict), f"{label}: event data not object: {record!r}"
    assert data.get("version") == "a2ui_v1", data
    assert data.get("type") == "secret_prompt", data
    assert data.get("conversationId") == "conv-1", data
    assert data.get("promptId") == "p-secret-c1", data
    assert data.get("surfaceId") == "s-secret-c1", data
    assert data.get("personId") == person_id, data
    payload = data.get("payload")
    assert isinstance(payload, dict), f"{label}: payload not object: {data!r}"
    assert payload.get("promptId") == "p-secret-c1", payload
    assert payload.get("surfaceId") == "s-secret-c1", payload
    assert payload.get("personId") == person_id, payload
    assert payload.get("status") == "open", payload
    extra = set(payload) - {"promptId", "surfaceId", "personId", "status"}
    assert not extra, (
        f"{label}: payload carries keys outside ids/status whitelist: {sorted(extra)}"
    )
    _assert_no_secret_content(record, label)


def _assert_secret_closed_event(
    record: dict,
    person_id: str,
    expected_reason: str,
    expected_cid: str = "conv-1",
) -> None:
    label = "S24 secret_prompt_closed"
    data = record.get("data")
    assert isinstance(data, dict), f"{label}: event data not object: {record!r}"
    assert data.get("version") == "a2ui_v1", data
    assert data.get("type") == "secret_prompt_closed", data
    assert data.get("conversationId") == expected_cid, data
    assert data.get("promptId") == "p-secret-c1", data
    assert data.get("surfaceId") == "s-secret-c1", data
    assert data.get("personId") == person_id, data
    payload = data.get("payload")
    assert isinstance(payload, dict), f"{label}: payload not object: {data!r}"
    assert payload.get("promptId") == "p-secret-c1", payload
    assert payload.get("surfaceId") == "s-secret-c1", payload
    assert payload.get("personId") == person_id, payload
    assert payload.get("reason") == expected_reason, payload
    extra = set(payload) - {"promptId", "surfaceId", "personId", "reason"}
    assert not extra, (
        f"{label}: payload carries keys outside ids/reason whitelist: {sorted(extra)}"
    )
    assert "status" not in payload, f"{label}: closed payload must not carry status"
    _assert_no_secret_content(record, label)


def _list_json(stack, token: str, label: str) -> dict:
    resp = stack.list_conversations(token)
    assert resp.status_code == 200, (
        f"{label}: GET /v1/conversations expected 200, got {resp.status_code}: "
        f"{resp.text[:400]}"
    )
    body = resp.json()
    _require_list_contract(body, label)
    return body


def _snapshot_json(stack, token: str, cid: str, label: str) -> dict:
    resp = stack.snapshot(token, cid)
    assert resp.status_code == 200, (
        f"{label}: GET /v1/conversations/{cid} expected 200, got "
        f"{resp.status_code}: {resp.text[:400]}"
    )
    body = resp.json()
    _require_snapshot_contract(body, label)
    return body


# ---------------------------------------------------------------------------
# S24-T1 — immediate notification from all-conversation SSE
# ---------------------------------------------------------------------------


def test_S24_T1_pending_item_fires_immediate_notification_under_2s(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T1")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(1.0)  # app subscribes to every conversation + snapshot resync

    t0 = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_APPROVAL_C2)
    ns = wait_app_notification(
        phone,
        lambda recs: len(recs) >= 1,
        timeout=6.0,
        description="app notification for a non-selected conversation prompt",
    )
    t1 = time.monotonic()
    elapsed = t1 - t0
    assert elapsed < 2.0, (
        f"S24-T1: immediate notification took {elapsed:.2f}s (must be < 2.0s)"
    )
    assert len(ns) == 1, (
        f"S24-T1: expected exactly one app notification, got {len(ns)}: {ns!r}"
    )
    notif = ns[0]
    assert notif.id == APP_NOTIFICATION_ID, (
        f"S24-T1: notification id must be {APP_NOTIFICATION_ID}, got {notif.id!r}"
    )
    assert notif.tag is None, f"S24-T1: tag must be null, got {notif.tag!r}"
    assert notif.channel_id == APP_CHANNEL_ID, (
        f"S24-T1: channel must be {APP_CHANNEL_ID!r}, got {notif.channel_id!r}"
    )
    assert notif.title == "Horizon", (
        f"S24-T1: title must be 'Horizon', got {notif.title!r}"
    )
    assert notif.text == "You have 1 pending item", (
        f"S24-T1: text must be 'You have 1 pending item', got {notif.text!r}"
    )
    assert notif.private is True, (
        "S24-T1: notification visibility must be VISIBILITY_PRIVATE, got "
        f"{notif.visibility!r} (raw: {notif.raw[:400]!r})"
    )

    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and any(
                isinstance(item, dict)
                and item.get("conversationId") == "conv-2"
                and item.get("promptId") == "p-approval-c2"
                for item in b.get("pendingItems", [])
            )
        ),
        timeout=5.0,
        description="gateway list reports conv-2 prompt pending",
    )
    assert body.get("pendingCount") == 1, body
    item = next(
        it
        for it in body["pendingItems"]
        if isinstance(it, dict) and it.get("promptId") == "p-approval-c2"
    )
    _require_pending_item_fields(item, "S24-T1")
    assert item.get("conversationId") == "conv-2", item
    assert item.get("kind") == "approval", item
    assert item.get("revision") == 1, item


def test_S24_T1_pending_item_fires_immediate_notification_under_2s_contract_channel_default_single(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversation(token, "conv-1", "Main")

    boot_pending_app(phone, repo_root, stack, token)

    raw = dumpsys_notification(phone)
    channels = parse_channels(raw, package="com.horizon.app")
    assert len(channels) == 1, (
        f"S24-T1 contract: app must own exactly ONE notification channel, got "
        f"{len(channels)}: {channels!r}; dumpsys snippet: {raw[:1200]!r}"
    )
    channel = channels[0]
    assert channel.id == APP_CHANNEL_ID, (
        f"S24-T1 contract: channel id must be {APP_CHANNEL_ID!r}, got "
        f"{channel.id!r}"
    )
    assert channel.importance == APP_CHANNEL_IMPORTANCE, (
        f"S24-T1 contract: channel importance must be "
        f"{APP_CHANNEL_IMPORTANCE} (DEFAULT), got {channel.importance!r}"
    )
    assert channel.name == APP_CHANNEL_NAME, (
        f"S24-T1 contract: channel name must be {APP_CHANNEL_NAME!r}, got "
        f"{channel.name!r}"
    )
    assert app_notifications(phone) == [], (
        "S24-T1 contract: no app notification may be posted before any "
        f"pending item exists: {app_notifications(phone)!r}"
    )


def test_S24_T1_pending_item_fires_immediate_notification_under_2s_contract_secret_prompt_counted_and_journaled_whitelist(
    pending_factory,
) -> None:
    stack = pending_factory(env={"HORIZON_SECRET_TTL_SECONDS": "2"})
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    person_id = owner["personId"]
    stack.create_conversation(token, "conv-1", "Main")
    _list_json(stack, token, "S24-T1 secret")

    stack.send_trigger(token, "conv-1", TRIGGER_SECRET_C1)

    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and any(
                isinstance(item, dict)
                and item.get("promptId") == "p-secret-c1"
                and item.get("kind") == "secret"
                for item in b.get("pendingItems", [])
            )
        ),
        timeout=5.0,
        description="open secret prompt counted in pending list",
    )
    item = next(
        it
        for it in body["pendingItems"]
        if isinstance(it, dict) and it.get("promptId") == "p-secret-c1"
    )
    _require_pending_item_fields(item, "S24-T1 secret")
    assert item.get("conversationId") == "conv-1", item
    assert item.get("kind") == "secret", item
    assert item.get("revision") is None, (
        f"S24-T1 secret: secret prompt revision must be null, got "
        f"{item.get('revision')!r}"
    )

    snapshot = stack.wait_snapshot(
        token,
        "conv-1",
        lambda s: (
            s.get("pendingCount") == 1
            and any(
                isinstance(it, dict) and it.get("promptId") == "p-secret-c1"
                for it in s.get("pendingItems", [])
            )
        ),
        timeout=5.0,
        description="secret prompt in conv-1 snapshot pendingItems",
    )
    _require_snapshot_contract(snapshot, "S24-T1 secret")
    assert snapshot.get("pendingCount") == 1, snapshot
    assert not any(
        isinstance(p, dict) and p.get("promptId") == "p-secret-c1"
        for p in snapshot.get("promptStates", [])
    ), f"S24-T1 secret: secret prompt leaked into promptStates: {snapshot!r}"

    # Replay from cursor 0: secret_prompt must now be journaled with a cursor.
    reader = stack.open_events(token, "conv-1", after=None)
    status = reader.wait_opened(timeout=5.0)
    assert status == 200, (
        f"S24-T1 secret: SSE expected 200, got {status}: {reader.body_text[:400]}"
    )
    record = reader.wait_for_record(
        lambda rec: (
            isinstance(rec.get("data"), dict)
            and rec["data"].get("type") == "secret_prompt"
            and _record_prompt_id(rec) == "p-secret-c1"
        ),
        timeout=5.0,
    )
    assert record.get("id") not in (None, ""), (
        "S24-T1 secret: journaled secret_prompt replay must carry an id "
        f"cursor: {record!r}"
    )
    _assert_secret_prompt_event(record, person_id)

    for canary in (SECRET_TITLE_CANARY, SECRET_DETAIL_CANARY):
        leaks = stack.scan_state_for(canary)
        assert leaks == [], (
            f"S24-T1 secret: canary {canary!r} present in gateway state dir / "
            f"journal bytes: {leaks!r}"
        )
        assert canary not in stack.gateway_log_text(), (
            f"S24-T1 secret: canary {canary!r} present in gateway log"
        )

    # Wait past TTL (2 s): sweep closes as abandoned and drops out of count.
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 0
        and not any(
            isinstance(it, dict) and it.get("promptId") == "p-secret-c1"
            for it in b.get("pendingItems", [])
        ),
        timeout=6.0,
        description="secret prompt TTL expiry clears pendingCount",
    )

    closed_reader = stack.open_events(token, "conv-1", after=None)
    closed_status = closed_reader.wait_opened(timeout=5.0)
    assert closed_status == 200, (
        f"S24-T1 secret: closed-event SSE expected 200, got "
        f"{closed_status}: {closed_reader.body_text[:400]}"
    )
    closed_record = closed_reader.wait_for_record(
        lambda rec: (
            isinstance(rec.get("data"), dict)
            and rec["data"].get("type") == "secret_prompt_closed"
            and _record_prompt_id(rec) == "p-secret-c1"
        ),
        timeout=5.0,
    )
    assert closed_record.get("id") not in (None, ""), (
        "S24-T1 secret: journaled secret_prompt_closed replay must carry an id "
        f"cursor: {closed_record!r}"
    )
    _assert_secret_closed_event(closed_record, person_id, "abandoned")

    for canary in (SECRET_TITLE_CANARY, SECRET_DETAIL_CANARY):
        assert stack.scan_state_for(canary) == [], (
            f"S24-T1 secret: canary {canary!r} leaked into state after close"
        )


# ---------------------------------------------------------------------------
# S24-T2 — resolve elsewhere retracts promptly
# ---------------------------------------------------------------------------


def test_S24_T2_resolved_elsewhere_retracts_notification_promptly(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T2")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)
    stack.send_trigger(token, "conv-2", TRIGGER_APPROVAL_C2)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T2")
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 1,
        timeout=5.0,
        description="pendingCount 1 before remote resolve",
    )

    # A SECOND, separate client for the same person (another device).
    second = stack.client(token)
    t_resolve = time.monotonic()
    stack.resolve_prompt(
        token, "conv-2", "p-approval-c2", 1, decision="deny", client=second
    )
    wait_no_app_notification(phone, timeout=4.0)
    t_gone = time.monotonic()
    elapsed = t_gone - t_resolve
    assert elapsed <= 3.0, (
        f"S24-T2: notification retraction took {elapsed:.2f}s (must be <= 3.0s)"
    )

    after = stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 0 and b.get("pendingItems") == [],
        timeout=5.0,
        description="gateway list cleared after remote resolve",
    )
    assert after.get("pendingCount") == 0, after
    assert after.get("pendingItems") == [], after
    assert app_notifications(phone) == [], (
        f"S24-T2: app notification remained after resolve: "
        f"{app_notifications(phone)!r}"
    )


def test_S24_T2_resolved_elsewhere_retracts_notification_promptly_contract_resolve_second_client_and_secret_close_api(
    pending_stack,
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    person_id = owner["personId"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T2 API")

    stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
    stack.send_trigger(token, "conv-2", TRIGGER_SECRET_C1)
    body = stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 2
        and len(b.get("pendingItems", [])) == 2,
        timeout=8.0,
        description="two open pending items across conversations",
    )
    items = body["pendingItems"]
    for item in items:
        _require_pending_item_fields(item, "S24-T2 API")
    triples = {
        (item["conversationId"], item["promptId"], item["kind"])
        for item in items
    }
    assert ("conv-1", "p-approval-c1", "approval") in triples, triples
    assert ("conv-2", "p-secret-c1", "secret") in triples, triples
    opened = [parse_ts(item["openedAt"]) for item in items]
    assert opened == sorted(opened), (
        f"S24-T2 API: pendingItems must be oldest-open first: {items!r}"
    )
    secret_item = next(it for it in items if it["promptId"] == "p-secret-c1")
    assert secret_item["revision"] is None, secret_item

    conv1_before = _snapshot_json(stack, token, "conv-1", "S24-T2 API")
    assert conv1_before.get("pendingCount") == 1, conv1_before
    assert len(conv1_before.get("pendingItems", [])) == 1, conv1_before
    assert conv1_before["pendingItems"][0].get("promptId") == "p-approval-c1"

    # Resolve the approval from a second client for the same person.
    second = stack.client(token)
    stack.resolve_prompt(
        token, "conv-1", "p-approval-c1", 1, decision="deny", client=second
    )
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 1
        and len(b.get("pendingItems", [])) == 1
        and b["pendingItems"][0].get("promptId") == "p-secret-c1",
        timeout=5.0,
        description="approval resolved, secret remains pending",
    )
    reader = stack.open_events(token, "conv-1", after=None)
    assert reader.wait_opened(timeout=5.0) == 200
    resolved = reader.wait_for_record(
        lambda rec: (
            isinstance(rec.get("data"), dict)
            and rec["data"].get("type") == "prompt_resolved"
            and _record_prompt_id(rec) == "p-approval-c1"
        ),
        timeout=5.0,
    )
    assert resolved.get("id") not in (None, ""), (
        f"S24-T2 API: prompt_resolved must be journaled with cursor: {resolved!r}"
    )

    # DELETE the secret via the second client.
    stack.dismiss_secret(token, "conv-2", "p-secret-c1", client=second)
    cleared = stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 0 and b.get("pendingItems") == [],
        timeout=5.0,
        description="secret dismissed clears pendingCount",
    )
    assert cleared.get("pendingCount") == 0, cleared
    assert cleared.get("pendingItems") == [], cleared

    conv2_after = _snapshot_json(stack, token, "conv-2", "S24-T2 API closed")
    assert conv2_after.get("pendingCount") == 0, conv2_after
    assert conv2_after.get("pendingItems") == [], conv2_after
    assert not any(
        isinstance(p, dict) and p.get("promptId") == "p-secret-c1"
        for p in conv2_after.get("promptStates", [])
    ), conv2_after

    secret_reader = stack.open_events(token, "conv-2", after=None)
    assert secret_reader.wait_opened(timeout=5.0) == 200
    closed = secret_reader.wait_for_record(
        lambda rec: (
            isinstance(rec.get("data"), dict)
            and rec["data"].get("type") == "secret_prompt_closed"
            and _record_prompt_id(rec) == "p-secret-c1"
        ),
        timeout=5.0,
    )
    assert closed.get("id") not in (None, ""), (
        f"S24-T2 API: secret_prompt_closed must be journaled with cursor: "
        f"{closed!r}"
    )
    _assert_secret_closed_event(
        closed, person_id, "dismissed", expected_cid="conv-2"
    )


def test_S24_T2_resolved_elsewhere_retracts_notification_promptly_contract_snapshot_resync_no_double_count(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T2 resync")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)
    stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
    stack.send_trigger(token, "conv-2", TRIGGER_APPROVAL_C2)
    _wait_single_count(phone, 2, timeout=10.0, label="S24-T2 resync")
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 2,
        timeout=5.0,
        description="two pending items before relaunch",
    )

    relaunch_to_chat(phone)
    _wait_single_count(phone, 2, timeout=10.0, label="S24-T2 resync relaunch")
    time.sleep(1.0)
    ns = app_notifications(phone)
    assert len(ns) == 1, (
        f"S24-T2 resync: reconnect/resync stacked or duplicated notifications: "
        f"{ns!r}"
    )
    assert ns[0].id == APP_NOTIFICATION_ID, ns
    assert ns[0].text == expected_pending_text(2), ns

    second = stack.client(token)
    stack.resolve_prompt(
        token, "conv-1", "p-approval-c1", 1, decision="deny", client=second
    )
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T2 resync after resolve")
    time.sleep(0.5)
    again = app_notifications(phone)
    assert len(again) == 1, (
        f"S24-T2 resync: notification must update in place, got {again!r}"
    )
    assert again[0].id == APP_NOTIFICATION_ID, again
    assert again[0].text == expected_pending_text(1), again


# ---------------------------------------------------------------------------
# S24-T3 — single follow-up then silence
# ---------------------------------------------------------------------------

INTERVAL = 10.0


def test_S24_T3_single_followup_then_silence_over_3x_interval(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T3")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    t_open = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_T3)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T3")

    body = stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 1
        and b.get("followUpIntervalSeconds") == 10,
        timeout=5.0,
        description="pending p-t3 with interval 10",
    )
    assert body.get("followUpIntervalSeconds") == 10, body
    snap = stack.wait_snapshot(
        token,
        "conv-2",
        lambda s: s.get("pendingCount") == 1
        and s.get("followUpIntervalSeconds") == 10,
        timeout=5.0,
        description="snapshot p-t3 interval 10",
    )
    assert snap.get("followUpIntervalSeconds") == 10, snap

    prefs = wait_prefs(
        phone,
        lambda p: p.get("followup_interval_seconds") == 10,
        timeout=6.0,
        description="followup_interval_seconds == 10",
    )
    assert prefs.get("followup_interval_seconds") == 10, prefs

    assert time.monotonic() - t_open < INTERVAL, (
        "S24-T3: test setup took longer than the interval before the pre-fire "
        "prefs assertion"
    )
    pre = read_prefs(phone)
    assert pre.get("followup_count_p-t3", 0) in (0, None), (
        f"S24-T3: follow-up fired before interval: prefs={pre!r}"
    )
    assert pre.get("followup_fired_p-t3") is not True, (
        f"S24-T3: followup_fired_p-t3 already true before interval: {pre!r}"
    )

    deadline = t_open + INTERVAL + 12.0
    t_fire = None
    last_prefs = None
    while time.monotonic() < deadline:
        last_prefs = read_prefs(phone)
        if (
            last_prefs.get("followup_fired_p-t3") is True
            and last_prefs.get("followup_count_p-t3") == 1
        ):
            t_fire = time.monotonic()
            break
        time.sleep(0.3)
    assert t_fire is not None, (
        "S24-T3: follow-up did not fire within the observation deadline; "
        f"prefs={last_prefs!r}"
    )
    elapsed_fire = t_fire - t_open
    assert elapsed_fire >= INTERVAL - 1.0, (
        f"S24-T3: follow-up fired too early ({elapsed_fire:.2f}s after open; "
        f"interval={INTERVAL}s)"
    )
    assert elapsed_fire <= INTERVAL + 8.0, (
        f"S24-T3: follow-up fired too late ({elapsed_fire:.2f}s after open; "
        f"interval={INTERVAL}s)"
    )

    _wait_single_count(phone, 1, timeout=5.0, label="S24-T3 after follow-up")

    # Silence: no further follow-up for 3x interval.
    obs_end = time.monotonic() + 3 * INTERVAL
    while time.monotonic() < obs_end:
        current = read_prefs(phone)
        assert current.get("followup_fired_p-t3") is True, (
            f"S24-T3: followup_fired_p-t3 did not stay true: {current!r}"
        )
        assert current.get("followup_count_p-t3") == 1, (
            f"S24-T3: follow-up fired more than once: {current!r}"
        )
        ns = app_notifications(phone)
        assert len(ns) == 1, (
            f"S24-T3: expected a single app notification during silence, got "
            f"{ns!r}"
        )
        assert ns[0].id == APP_NOTIFICATION_ID, ns
        assert ns[0].text == expected_pending_text(1), ns
        time.sleep(1.0)


def test_S24_T3_single_followup_then_silence_over_3x_interval_contract_interval_from_gateway_default_180(
    pending_factory,
) -> None:
    stack_default = pending_factory(
        env={"HORIZON_FOLLOWUP_INTERVAL_SECONDS": None}
    )
    owner = stack_default.pair_owner("Owner phone")
    token = owner["token"]
    stack_default.create_conversation(token, "conv-1", "Main")
    body_default = _list_json(
        stack_default, token, "S24-T3 default 180 list"
    )
    assert body_default.get("followUpIntervalSeconds") == 180, (
        "S24-T3 contract: gateway default followUpIntervalSeconds must be 180, "
        f"got {body_default.get('followUpIntervalSeconds')!r}"
    )
    snap_default = _snapshot_json(
        stack_default, token, "conv-1", "S24-T3 default 180 snapshot"
    )
    assert snap_default.get("followUpIntervalSeconds") == 180, (
        "S24-T3 contract: snapshot default followUpIntervalSeconds must be "
        f"180, got {snap_default.get('followUpIntervalSeconds')!r}"
    )

    stack_ten = pending_factory(
        env={"HORIZON_FOLLOWUP_INTERVAL_SECONDS": "10"}
    )
    owner2 = stack_ten.pair_owner("Owner phone")
    token2 = owner2["token"]
    stack_ten.create_conversation(token2, "conv-1", "Main")
    body_ten = _list_json(stack_ten, token2, "S24-T3 interval 10 list")
    assert body_ten.get("followUpIntervalSeconds") == 10, (
        "S24-T3 contract: overridden followUpIntervalSeconds must be 10, got "
        f"{body_ten.get('followUpIntervalSeconds')!r}"
    )
    snap_ten = _snapshot_json(
        stack_ten, token2, "conv-1", "S24-T3 interval 10 snapshot"
    )
    assert snap_ten.get("followUpIntervalSeconds") == 10, (
        "S24-T3 contract: snapshot overridden followUpIntervalSeconds must be "
        f"10, got {snap_ten.get('followUpIntervalSeconds')!r}"
    )


def test_S24_T3_single_followup_then_silence_over_3x_interval_contract_process_death_no_double_followup(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T3 process death")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    t_open = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_T3)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T3 process death")
    wait_prefs(
        phone,
        lambda p: p.get("followup_interval_seconds") == 10,
        timeout=6.0,
        description="interval persisted before force-stop",
    )

    # Kill and relaunch + AUTH before the follow-up deadline.
    phone.force_stop()
    time.sleep(0.3)
    relaunch_to_chat(phone)

    deadline = max(t_open + INTERVAL + 10.0, time.monotonic() + 8.0)
    t_fire = None
    last_prefs = None
    while time.monotonic() < deadline:
        last_prefs = read_prefs(phone)
        if (
            last_prefs.get("followup_fired_p-t3") is True
            and last_prefs.get("followup_count_p-t3") == 1
        ):
            t_fire = time.monotonic()
            break
        time.sleep(0.4)
    assert t_fire is not None, (
        "S24-T3 process death: follow-up did not fire exactly once after "
        f"relaunch; prefs={last_prefs!r}"
    )
    assert last_prefs.get("followup_count_p-t3") == 1, last_prefs
    assert last_prefs.get("followup_fired_p-t3") is True, last_prefs

    _wait_single_count(phone, 1, timeout=5.0, label="S24-T3 process death")
    obs_end = time.monotonic() + INTERVAL
    while time.monotonic() < obs_end:
        current = read_prefs(phone)
        assert current.get("followup_fired_p-t3") is True, current
        assert current.get("followup_count_p-t3") == 1, (
            f"S24-T3 process death: follow-up double-fired: {current!r}"
        )
        ns = app_notifications(phone)
        assert len(ns) == 1, (
            f"S24-T3 process death: expected one notification, got {ns!r}"
        )
        assert ns[0].id == APP_NOTIFICATION_ID, ns
        assert ns[0].text == expected_pending_text(1), ns
        time.sleep(1.0)


def test_S24_T3_single_followup_then_silence_over_3x_interval_contract_offline_followup_fires_no_network_constraint(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T3 offline")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    t_open = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_T3)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T3 offline")
    wait_prefs(
        phone,
        lambda p: p.get("followup_interval_seconds") == 10,
        timeout=6.0,
        description="interval persisted before gateway stops",
    )

    # Take the gateway offline: SSE drops; the follow-up must have no network
    # constraint and must not cancel the notification on a guess.
    stack.stop()
    time.sleep(0.5)
    ns = app_notifications(phone)
    assert len(ns) == 1, (
        f"S24-T3 offline: notification changed/cancelled after gateway "
        f"disconnect: {ns!r}"
    )
    assert ns[0].id == APP_NOTIFICATION_ID, ns
    assert ns[0].text == expected_pending_text(1), ns

    deadline = max(t_open + INTERVAL + 10.0, time.monotonic() + 8.0)
    t_fire = None
    last_prefs = None
    while time.monotonic() < deadline:
        last_prefs = read_prefs(phone)
        if (
            last_prefs.get("followup_fired_p-t3") is True
            and last_prefs.get("followup_count_p-t3") == 1
        ):
            t_fire = time.monotonic()
            break
        time.sleep(0.4)
    assert t_fire is not None, (
        "S24-T3 offline: follow-up did not fire while gateway stopped; "
        f"prefs={last_prefs!r}"
    )
    current = read_prefs(phone)
    assert current.get("followup_fired_p-t3") is True, current
    assert current.get("followup_count_p-t3") == 1, current

    after = app_notifications(phone)
    assert len(after) == 1, (
        f"S24-T3 offline: expected single notification at last-known count, "
        f"got {after!r}"
    )
    assert after[0].id == APP_NOTIFICATION_ID, after
    assert after[0].text == expected_pending_text(1), after
    time.sleep(1.0)
    again = app_notifications(phone)
    assert len(again) == 1, again
    assert again[0].id == APP_NOTIFICATION_ID, again
    assert again[0].text == expected_pending_text(1), again


# ---------------------------------------------------------------------------
# S24-T4 — resolve before deadline cancels follow-up
# ---------------------------------------------------------------------------


def test_S24_T4_resolve_before_deadline_cancels_followup(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T4")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    t_open = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_T4)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T4")

    target = t_open + 2.0
    while True:
        remaining = target - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.1, remaining))

    second = stack.client(token)
    t_resolve = time.monotonic()
    stack.resolve_prompt(
        token, "conv-2", "p-t4", 1, decision="deny", client=second
    )
    wait_no_app_notification(phone, timeout=4.0)
    t_gone = time.monotonic()
    elapsed = t_gone - t_resolve
    assert elapsed <= 3.0, (
        f"S24-T4: notification retraction took {elapsed:.2f}s (must be <= 3.0s)"
    )

    obs_until = t_open + 2.5 * INTERVAL
    while time.monotonic() < obs_until:
        ns = app_notifications(phone)
        assert ns == [], (
            "S24-T4: notification re-appeared before 2.5x interval: "
            f"{ns!r}"
        )
        prefs = read_prefs(phone)
        assert prefs.get("followup_count_p-t4", 0) in (0, None), (
            f"S24-T4: follow-up executed after resolution: {prefs!r}"
        )
        assert prefs.get("followup_fired_p-t4") is not True, (
            f"S24-T4: followup_fired_p-t4 true after resolution: {prefs!r}"
        )
        time.sleep(0.25)

    assert app_notifications(phone) == [], (
        "S24-T4: notification present after 2.5x interval: "
        f"{app_notifications(phone)!r}"
    )
    final = read_prefs(phone)
    assert final.get("followup_count_p-t4", 0) in (0, None), final
    assert final.get("followup_fired_p-t4") is not True, final


def test_S24_T4_resolve_before_deadline_cancels_followup_contract_resolve_missed_while_dead_cancels_on_resync(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S24-T4 dead")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    t_open = time.monotonic()
    stack.send_trigger(token, "conv-2", TRIGGER_T4)
    _wait_single_count(phone, 1, timeout=10.0, label="S24-T4 dead")
    wait_prefs(
        phone,
        lambda p: p.get("followup_interval_seconds") == 10,
        timeout=6.0,
        description="interval persisted before force-stop",
    )

    phone.force_stop()
    time.sleep(0.3)
    second = stack.client(token)
    stack.resolve_prompt(
        token, "conv-2", "p-t4", 1, decision="deny", client=second
    )
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 0 and b.get("pendingItems") == [],
        timeout=5.0,
        description="gateway pending cleared while app dead",
    )

    relaunch_to_chat(phone)
    wait_no_app_notification(phone, timeout=8.0)

    obs_until = max(time.monotonic() + 1.5, t_open + INTERVAL + 2.5)
    while time.monotonic() < obs_until:
        ns = app_notifications(phone)
        assert ns == [], (
            "S24-T4 dead: notification present after resync / past deadline: "
            f"{ns!r}"
        )
        prefs = read_prefs(phone)
        assert prefs.get("followup_count_p-t4", 0) in (0, None), (
            f"S24-T4 dead: follow-up fired after resolve-while-dead: {prefs!r}"
        )
        assert prefs.get("followup_fired_p-t4") is not True, (
            f"S24-T4 dead: followup_fired_p-t4 true after resolve-while-dead: "
            f"{prefs!r}"
        )
        time.sleep(0.5)
