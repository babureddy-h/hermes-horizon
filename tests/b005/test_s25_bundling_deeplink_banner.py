"""S25 — pending bundling, notification preview, lock-gated deep link, banner.

Pass-2 cases for Batch B005 / Feature F05 (R-028..R-032).  Every test is a hard
failure at the pre-build baseline (no skip/xfail), and every device flow boots
through the frozen harness seams (`pm clear` -> AUTH -> PAIR -> chat).
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from helpers.adb_utils import APP_PACKAGE, KEYCODE_HOME
from helpers.b003_ui import (
    app_alive,
    dump_nodes,
    has_desc,
    logcat_dump,
    tap_desc,
    wait_desc,
    wait_nodes,
)
from helpers.b004_identity import parse_ts
from helpers.b005_notify import (
    APP_CHANNEL_ID,
    APP_CHANNEL_IMPORTANCE,
    APP_NOTIFICATION_ID,
    app_notifications,
    assert_no_permission_dialog,
    clear_logcat,
    deny_permission_dialog,
    dumpsys_notification,
    expand_notification_shade,
    expected_pending_text,
    parse_channels,
    parse_notifications,
    tap_shade_text,
    wait_app_notification,
    wait_no_app_notification,
    wait_permission_dialog,
    wait_shade_text,
)
from helpers.b005_pending import (
    APPROVAL_C2_DETAIL_CANARY,
    APPROVAL_C2_TITLE_CANARY,
    APPROVAL_DETAIL_CANARY,
    APPROVAL_FALLBACK_CANARY,
    APPROVAL_TITLE_CANARY,
    CONV_TITLE_CANARY,
    FORM_FIELD_CANARY,
    FORM_TITLE_CANARY,
    SECRET_DETAIL_CANARY,
    SECRET_TITLE_CANARY,
    T3_DETAIL_CANARY,
    T3_TITLE_CANARY,
    T4_DETAIL_CANARY,
    T4_TITLE_CANARY,
    TRIGGER_APPROVAL_C1,
    TRIGGER_APPROVAL_C2,
    TRIGGER_FORM_C1,
    TRIGGER_MARKER,
    TRIGGER_S2,
    TRIGGER_S3,
    TRIGGER_SECRET_C1,
    TRIGGER_T3,
)
from helpers.b005_ui import (
    BANNER_DESC,
    BANNER_DISMISS_DESC,
    assert_banner_stays_hidden,
    assert_locked_no_chat_or_surface,
    banner_desc_matches,
    banner_dismiss_nodes,
    banner_nodes,
    banner_text_matches,
    boot_pending_app,
    broadcast_auth_result,
    conversation_item_selected,
    has_pending_banner,
    locked_state_present,
    relaunch_to_chat,
    surface_open_present,
    tap_pending_banner,
    tap_pending_banner_dismiss,
    wait_locked_state,
    wait_chat_screen,
    wait_conversation_selected,
    wait_deep_link_target,
    wait_pending_banner_gone,
    wait_pending_banner_strict,
    wait_surface_open,
)

PENDING_ITEM_KEYS = (
    "conversationId",
    "promptId",
    "kind",
    "revision",
    "openedAt",
)

ALL_CANARIES = (
    CONV_TITLE_CANARY,
    APPROVAL_TITLE_CANARY,
    APPROVAL_DETAIL_CANARY,
    APPROVAL_FALLBACK_CANARY,
    APPROVAL_C2_TITLE_CANARY,
    APPROVAL_C2_DETAIL_CANARY,
    FORM_TITLE_CANARY,
    FORM_FIELD_CANARY,
    SECRET_TITLE_CANARY,
    SECRET_DETAIL_CANARY,
    T3_TITLE_CANARY,
    T3_DETAIL_CANARY,
    T4_TITLE_CANARY,
    T4_DETAIL_CANARY,
)

T2_CANARIES = (
    CONV_TITLE_CANARY,
    APPROVAL_TITLE_CANARY,
    APPROVAL_DETAIL_CANARY,
    APPROVAL_FALLBACK_CANARY,
)

NOTIFICATION_FORBIDDEN_WORDS = (
    "canary",
    "conv",
    "conversation",
    "sender",
    "approval",
    "form",
    "secret",
    "fallback",
    "detail",
    "title",
)

FORBIDDEN_DESCRIPTOR_KEYS = {
    "title",
    "description",
    "details",
    "text",
    "fallbackText",
    "props",
    "sender",
    "payload",
    "displayText",
    "ask",
    "promptRevision",
    "surface",
}


# ---------------------------------------------------------------------------
# Frozen contract helpers (shared by API contract tests)
# ---------------------------------------------------------------------------


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_pending_item_fields(item, label: str) -> None:
    assert isinstance(item, dict), f"{label}: pending item not object: {item!r}"
    for key in PENDING_ITEM_KEYS:
        assert key in item, f"{label}: pendingItem missing {key!r}: {item!r}"
    assert isinstance(item["conversationId"], str) and item["conversationId"], item
    assert isinstance(item["promptId"], str) and item["promptId"], item
    assert isinstance(item["kind"], str) and item["kind"], item
    assert item["revision"] is None or _is_int(item["revision"]), item
    assert isinstance(item["openedAt"], str) and item["openedAt"], item
    parse_ts(item["openedAt"])


def _require_list_contract(body, label: str) -> None:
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


def _require_snapshot_contract(snapshot, label: str) -> None:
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


def _assert_no_pending_details(items: list, label: str) -> None:
    blob = json.dumps(items, ensure_ascii=False).lower()
    for canary in ALL_CANARIES:
        assert canary.lower() not in blob, (
            f"{label}: canary {canary!r} leaked into pendingItems: {blob[:800]}"
        )
    for item in items:
        forbidden = FORBIDDEN_DESCRIPTOR_KEYS & set(item.keys())
        assert not forbidden, (
            f"{label}: pendingItem carries detail keys {sorted(forbidden)}: {item!r}"
        )


def _descriptor_order_key(item: dict) -> tuple:
    return (parse_ts(item["openedAt"]), item["promptId"])


def _assert_oldest_first(items: list, label: str) -> None:
    assert items == sorted(items, key=_descriptor_order_key), (
        f"{label}: pendingItems must be ordered oldest-open first "
        f"(ascending openedAt, tie-break promptId): {items!r}"
    )


# ---------------------------------------------------------------------------
# Device notification / lock helpers
# ---------------------------------------------------------------------------


def _wait_single_notification(
    device, count: int, timeout: float = 15.0, label: str = "S25"
):
    expected = expected_pending_text(count)
    ns = wait_app_notification(
        device,
        lambda recs: (
            len(recs) == 1
            and recs[0].id == APP_NOTIFICATION_ID
            and recs[0].text == expected
        ),
        timeout=timeout,
        description=f"single app notification {expected!r}",
    )
    notif = ns[0]
    assert len(ns) == 1, (
        f"{label}: expected exactly one app notification, got {len(ns)}: {ns!r}"
    )
    assert notif.id == APP_NOTIFICATION_ID, (
        f"{label}: notification id must be {APP_NOTIFICATION_ID}, got {notif.id!r}"
    )
    assert notif.tag is None, f"{label}: tag must be null, got {notif.tag!r}"
    assert notif.channel_id == APP_CHANNEL_ID, (
        f"{label}: channel must be {APP_CHANNEL_ID!r}, got {notif.channel_id!r}"
    )
    assert notif.title == "Horizon", (
        f"{label}: title must be 'Horizon', got {notif.title!r}"
    )
    assert notif.text == expected, (
        f"{label}: text must be {expected!r}, got {notif.text!r}"
    )
    assert notif.private is True, (
        f"{label}: visibility must be VISIBILITY_PRIVATE, got "
        f"{notif.visibility!r} (raw: {notif.raw[:400]!r})"
    )
    return notif


def _assert_locked_in_app(nodes: list, label: str) -> None:
    """Locked = app lock marker (com.horizon.app) OR Android auth prompt."""
    assert_locked_no_chat_or_surface(nodes)
    assert locked_state_present(nodes), (
        f"{label}: locked state missing — neither horizon_locked from "
        f"{APP_PACKAGE} nor the Android auth/credential prompt is present: "
        f"{[(n.desc, n.package) for n in nodes if 'horizon' in (n.desc or '').lower()][:10]!r}"
    )


def _has_any_desc(nodes: list, needle: str) -> bool:
    needle_l = needle.lower()
    return any(needle_l in (n.desc or "").lower() for n in nodes)


def _background_and_tap_notification(device, count: int, label: str) -> list:
    device.keyevent(KEYCODE_HOME)
    time.sleep(0.7)
    expand_notification_shade(device)
    wait_shade_text(device, expected_pending_text(count), timeout=12.0)
    tap_shade_text(device, expected_pending_text(count), timeout=12.0)
    return wait_locked_state(device, timeout=8.0)


def _prepare_deep_link_device(phone, repo_root, stack, token: str) -> None:
    """Boot paired on conv-1 with a marker message, pending surface s2 in conv-2."""
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T3 setup")
    boot_pending_app(phone, repo_root, stack, token)
    stack.send_trigger(token, "conv-1", TRIGGER_MARKER)
    wait_desc(phone, "horizon_message_msg-turn-marker", timeout=15.0)
    stack.send_trigger(token, "conv-2", TRIGGER_S2)
    _wait_single_notification(phone, 1, timeout=15.0, label="S25-T3 setup")
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and len(b.get("pendingItems", [])) == 1
            and isinstance(b["pendingItems"][0], dict)
            and b["pendingItems"][0].get("conversationId") == "conv-2"
            and b["pendingItems"][0].get("promptId") == "p-s2"
        ),
        timeout=10.0,
        description="pending s2 descriptor on conv-2",
    )


# ---------------------------------------------------------------------------
# S25-T1 — rapid items bundle into one count-only notification
# ---------------------------------------------------------------------------


def test_S25_T1_rapid_four_items_single_bundled_notification_count_4(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T1")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(1.0)

    # Four pending items fired back to back without waiting across conv-1/2.
    for cid, trigger in (
        ("conv-1", TRIGGER_APPROVAL_C1),
        ("conv-1", TRIGGER_FORM_C1),
        ("conv-2", TRIGGER_APPROVAL_C2),
        ("conv-2", TRIGGER_T3),
    ):
        stack.send_trigger(token, cid, trigger)

    _wait_single_notification(phone, 4, timeout=15.0, label="S25-T1")
    time.sleep(0.8)
    ns = app_notifications(phone)
    assert len(ns) == 1, (
        f"S25-T1: notifications stacked instead of one bundled notice: {ns!r}"
    )
    assert ns[0].id == APP_NOTIFICATION_ID, ns
    assert ns[0].tag is None, ns
    assert ns[0].channel_id == APP_CHANNEL_ID, ns
    assert ns[0].title == "Horizon", ns
    assert ns[0].text == expected_pending_text(4), ns
    assert ns[0].private is True, ns

    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 4
            and len(b.get("pendingItems", [])) == 4
        ),
        timeout=10.0,
        description="four pending items in gateway list",
    )
    _require_list_contract(body, "S25-T1")
    assert body["pendingCount"] == 4, body
    items = body["pendingItems"]
    assert len(items) == 4, items
    for item in items:
        _require_pending_item_fields(item, "S25-T1")
    assert sum(conv["pendingCount"] for conv in body["conversations"]) == 4, (
        f"S25-T1: per-conversation pendingCount must sum to 4: "
        f"{body['conversations']!r}"
    )
    _assert_oldest_first(items, "S25-T1")
    expected = {
        ("conv-1", "p-approval-c1", "approval", 1),
        ("conv-1", "p-form-c1", "form", 1),
        ("conv-2", "p-approval-c2", "approval", 1),
        ("conv-2", "p-t3", "approval", 1),
    }
    got = {
        (it["conversationId"], it["promptId"], it["kind"], it["revision"])
        for it in items
    }
    assert got == expected, (
        f"S25-T1: unexpected pending descriptors; got={got!r}, "
        f"expected={expected!r}"
    )


def test_S25_T1_rapid_four_items_single_bundled_notification_count_4_contract_pending_items_order_and_kinds_api(
    pending_stack,
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T1 API")

    # Rapid triggers with three different prompt kinds (approval, form, secret).
    stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
    stack.send_trigger(token, "conv-2", TRIGGER_FORM_C1)
    stack.send_trigger(token, "conv-2", TRIGGER_SECRET_C1)

    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 3
            and len(b.get("pendingItems", [])) == 3
        ),
        timeout=10.0,
        description="three pending items (approval + form + secret)",
    )
    _require_list_contract(body, "S25-T1 API")
    items = body["pendingItems"]
    assert body["pendingCount"] == len(items) == 3, body
    for item in items:
        _require_pending_item_fields(item, "S25-T1 API")

    expected = {
        ("conv-1", "p-approval-c1", "approval", 1),
        ("conv-2", "p-form-c1", "form", 1),
        ("conv-2", "p-secret-c1", "secret", None),
    }
    got = {
        (it["conversationId"], it["promptId"], it["kind"], it["revision"])
        for it in items
    }
    assert got == expected, (
        f"S25-T1 API: unexpected descriptors; got={got!r}, expected={expected!r}"
    )
    secret_item = next(it for it in items if it["promptId"] == "p-secret-c1")
    assert secret_item["kind"] == "secret", secret_item
    assert secret_item["revision"] is None, secret_item
    _assert_oldest_first(items, "S25-T1 API")
    _assert_no_pending_details(items, "S25-T1 API")

    list_by_pid = {it["promptId"]: it for it in items}
    expected_counts = {"conv-1": 1, "conv-2": 2}
    for cid, expected_count in expected_counts.items():
        snap = _snapshot_json(stack, token, cid, f"S25-T1 API snapshot {cid}")
        assert snap.get("pendingCount") == expected_count, (
            f"S25-T1 API: {cid} snapshot pendingCount must be {expected_count}: "
            f"{snap.get('pendingCount')!r}"
        )
        snap_items = snap.get("pendingItems", [])
        assert len(snap_items) == expected_count, snap_items
        for sitem in snap_items:
            _require_pending_item_fields(sitem, "S25-T1 API snapshot")
            assert sitem["conversationId"] == cid, sitem
            lit = list_by_pid[sitem["promptId"]]
            for key in PENDING_ITEM_KEYS:
                assert sitem[key] == lit[key], (
                    f"S25-T1 API: list/snapshot disagree for "
                    f"{sitem['promptId']}.{key}: list={lit[key]!r} "
                    f"snapshot={sitem[key]!r}"
                )
        _assert_oldest_first(snap_items, "S25-T1 API snapshot")
        _assert_no_pending_details(snap_items, "S25-T1 API snapshot")


# ---------------------------------------------------------------------------
# S25-T2 — count-only notification chrome and static prohibitions
# ---------------------------------------------------------------------------


def test_S25_T2_notification_preview_generic_count_only_no_details(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T2")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)
    clear_logcat(phone)

    # Approval prompt in conv-2 (canary conversation title, title/details/fallback).
    stack.send_trigger(token, "conv-2", TRIGGER_APPROVAL_C1)
    wait_app_notification(
        phone,
        lambda recs: (
            len(recs) >= 1
            and any(rec.text == expected_pending_text(1) for rec in recs)
        ),
        timeout=15.0,
        description="app notification 'You have 1 pending item'",
    )

    raw_dump = dumpsys_notification(phone)
    parsed = parse_notifications(raw_dump)
    assert len(parsed) == 1, (
        f"S25-T2: expected exactly one app notification, got {len(parsed)}: "
        f"{parsed!r}"
    )
    notif = parsed[0]
    assert notif.title == "Horizon", (
        f"S25-T2: title must be 'Horizon', got {notif.title!r}"
    )
    assert re.fullmatch(r"You have 1 pending item", notif.text or ""), (
        f"S25-T2: text must be the generic count phrase, got {notif.text!r}"
    )
    assert notif.private is True, (
        f"S25-T2: visibility must be VISIBILITY_PRIVATE, got "
        f"{notif.visibility!r} (raw: {notif.raw[:400]!r})"
    )
    assert notif.channel_id == APP_CHANNEL_ID, (
        f"S25-T2: channel must be {APP_CHANNEL_ID!r}, got {notif.channel_id!r}"
    )
    assert notif.id == APP_NOTIFICATION_ID, notif
    assert notif.tag is None, notif

    record_l = notif.raw.lower()
    for canary in T2_CANARIES:
        assert canary.lower() not in record_l, (
            f"S25-T2: canary {canary!r} leaked into notification record: "
            f"{notif.raw[:1200]!r}"
        )
    for forbidden in (
        "bigtextstyle",
        "bigtext",
        "customcontentview",
        "customview",
        "remoteviews",
    ):
        assert forbidden not in record_l, (
            f"S25-T2: forbidden notification chrome {forbidden!r} in record: "
            f"{notif.raw[:1200]!r}"
        )

    channels = parse_channels(raw_dump, package=APP_PACKAGE)
    pending_channels = [c for c in channels if c.id == APP_CHANNEL_ID]
    assert pending_channels, (
        f"S25-T2: channel {APP_CHANNEL_ID!r} missing from channels: {channels!r}"
    )
    assert pending_channels[0].importance == APP_CHANNEL_IMPORTANCE, (
        f"S25-T2: channel importance must be {APP_CHANNEL_IMPORTANCE}, got "
        f"{pending_channels[0].importance!r}"
    )

    chrome = f"{notif.title or ''} {notif.text or ''}".lower()
    for word in NOTIFICATION_FORBIDDEN_WORDS:
        assert word not in chrome, (
            f"S25-T2: notification title/text carries forbidden detail word "
            f"{word!r}: {chrome!r}"
        )

    log_l = logcat_dump(phone).lower()
    for canary in T2_CANARIES:
        assert canary.lower() not in log_l, (
            f"S25-T2: canary {canary!r} present in logcat after notification"
        )
    assert "canary-" not in log_l, (
        "S25-T2: canary marker text present in logcat after notification"
    )


# --- S25-T2 static contract helpers ----------------------------------------


def _strip_kotlin_comments(text: str) -> str:
    """Strip // and /* */ comments while preserving string literals."""
    out: list = []
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            newline = text.find("\n", index)
            if newline < 0:
                break
            index = newline
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                break
            out.append("\n" * text[index : end + 2].count("\n"))
            index = end + 2
            continue
        if text.startswith('"""', index):
            end = text.find('"""', index + 3)
            if end < 0:
                out.append(text[index:])
                break
            out.append(text[index : end + 3])
            index = end + 3
            continue
        char = text[index]
        if char == '"':
            cursor = index + 1
            while cursor < length:
                if text[cursor] == "\\":
                    cursor += 2
                    continue
                if text[cursor] == '"':
                    cursor += 1
                    break
                cursor += 1
            out.append(text[index:cursor])
            index = cursor
            continue
        if char == "'":
            cursor = index + 1
            while cursor < length:
                if text[cursor] == "\\":
                    cursor += 2
                    continue
                if text[cursor] == "'":
                    cursor += 1
                    break
                cursor += 1
            out.append(text[index:cursor])
            index = cursor
            continue
        out.append(char)
        index += 1
    return "".join(out)


_SKIP_DIR_NAMES = {"build", ".gradle", ".idea", ".git"}


def _walk_android(repo_root: Path):
    root = repo_root / "android"
    assert root.is_dir(), f"android/ tree missing at {root}"
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in _SKIP_DIR_NAMES for part in rel_parts):
            continue
        yield path


def _kotlin_main_sources(repo_root: Path) -> list:
    root = repo_root / "android"
    out = []
    for path in _walk_android(repo_root):
        if path.suffix != ".kt":
            continue
        rel_parts = path.relative_to(root).parts
        if "src" not in rel_parts:
            continue
        index = rel_parts.index("src")
        if index + 1 >= len(rel_parts) or rel_parts[index + 1] != "main":
            continue
        out.append(path)
    return out


def test_S25_T2_notification_preview_generic_count_only_no_details_contract_notifier_static_count_only_and_prohibitions(
    repo_root,
) -> None:
    android_root = repo_root / "android"
    sources = _kotlin_main_sources(repo_root)

    stripped_by_path = {}
    for path in sources:
        stripped_by_path[path] = _strip_kotlin_comments(
            path.read_text(encoding="utf-8", errors="replace")
        )

    notifier_files = []
    for path, text in stripped_by_path.items():
        rel_parts = path.relative_to(android_root).parts
        under_app_or_feature = bool(rel_parts) and rel_parts[0] in (
            "app",
            "feature",
        )
        name = path.name
        if "NotificationCompat.Builder" in text or (
            under_app_or_feature and ("Notifier" in name or "Pending" in name)
        ):
            notifier_files.append(path)

    assert notifier_files, (
        "S25-T2 contract: no F05 notification-layer Kotlin source found under "
        "android/ (expected a main source referencing "
        "`NotificationCompat.Builder` or named *Notifier*.kt / *Pending*.kt "
        "under android/app or android/feature). This is the RED baseline state "
        "before the Batch B005 notification layer exists."
    )

    scheduler_tokens = (
        "pending_followup_",
        "followup_fired_",
        "followup_count_",
        "followup_interval_seconds",
        "OneTimeWorkRequest",
    )
    layer_files = {path: stripped_by_path[path] for path in notifier_files}
    for path, text in stripped_by_path.items():
        if path in layer_files:
            continue
        if any(token in text for token in scheduler_tokens):
            layer_files[path] = text

    notifier_text = "\n".join(
        stripped_by_path[path] for path in sorted(notifier_files)
    )
    assert "VISIBILITY_PRIVATE" in notifier_text, (
        "S25-T2 contract: notification layer must set VISIBILITY_PRIVATE"
    )
    assert "IMPORTANCE_DEFAULT" in notifier_text, (
        "S25-T2 contract: notification layer must use IMPORTANCE_DEFAULT"
    )
    assert APP_CHANNEL_ID in notifier_text, (
        f"S25-T2 contract: notification layer must use channel id "
        f"{APP_CHANNEL_ID!r}"
    )
    assert re.search(r"(?<![0-9A-Za-z_])1001(?![0-9A-Za-z_])", notifier_text), (
        "S25-T2 contract: notification layer must use notification id 1001"
    )
    assert "Horizon" in notifier_text, (
        "S25-T2 contract: notification layer must use the fixed 'Horizon' title"
    )
    normalized = re.sub(r"\s+", " ", notifier_text)
    assert "You have" in normalized, (
        "S25-T2 contract: count-only copy must use the 'You have ...' template"
    )
    assert re.search(r"You have [^\n]{0,32}pending item(?!s)", normalized), (
        "S25-T2 contract: singular template 'You have N pending item' missing"
    )
    assert re.search(r"You have [^\n]{0,32}pending items", normalized), (
        "S25-T2 contract: plural template 'You have N pending items' missing"
    )

    forbidden_literals = (
        "BigTextStyle",
        "setCustomContentView",
        "androidx.datastore",
        "DataStore",
        "AlarmManager",
        "PeriodicWorkRequest",
    )
    content_field_re = re.compile(
        r"(?<![A-Za-z0-9_])(?:surface|props|sender|displayText|fallbackText|"
        r"promptRevision|ask|payload)(?![A-Za-z0-9_])"
    )
    for path in sorted(layer_files):
        text = layer_files[path]
        rel = path.relative_to(repo_root)
        for literal in forbidden_literals:
            assert literal not in text, (
                f"S25-T2 contract: forbidden {literal!r} in F05 notification "
                f"sources: {rel}"
            )
        assert not re.search(r"setStyle\s*\(", text), (
            f"S25-T2 contract: forbidden setStyle(...) call in F05 "
            f"notification sources: {rel}"
        )
        match = content_field_re.search(text)
        assert not match, (
            f"S25-T2 contract: F05 notification/follow-up source {rel} "
            f"references prompt content field {match.group(0)!r}"
        )

    android_ns = "{http://schemas.android.com/apk/res/android}"
    tools_ns = "{http://schemas.android.com/tools}"
    allowlisted = {
        "android.permission.INTERNET",
        "android.permission.ACCESS_NETWORK_STATE",
        "android.permission.USE_BIOMETRIC",
        "android.permission.POST_NOTIFICATIONS",
    }
    manifests = [p for p in _walk_android(repo_root) if p.name == "AndroidManifest.xml"]
    assert manifests, "S25-T2 contract: no AndroidManifest.xml found under android/"
    declared = set()
    for manifest in manifests:
        root = ET.parse(manifest).getroot()
        for element in root.iter("uses-permission"):
            if element.attrib.get(tools_ns + "node") == "remove":
                continue
            name = element.attrib.get(android_ns + "name")
            if name:
                declared.add(name)
    assert declared == allowlisted, (
        "S25-T2 contract: AndroidManifest permissions must stay the 4-item "
        f"allowlist; declared={sorted(declared)!r} expected={sorted(allowlisted)!r}"
    )

    exact_alarm_hits = []
    for path in _walk_android(repo_root):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"SCHEDULE_EXACT_ALARM" in data:
            exact_alarm_hits.append(str(path.relative_to(repo_root)))
    assert not exact_alarm_hits, (
        "S25-T2 contract: SCHEDULE_EXACT_ALARM found under android/: "
        f"{exact_alarm_hits!r}"
    )


# ---------------------------------------------------------------------------
# S25-T3 — lock-gated deep link on notification tap
# ---------------------------------------------------------------------------


def test_S25_T3_tap_while_locked_prompts_biometric_then_deep_links_to_item(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    _prepare_deep_link_device(phone, repo_root, stack, token)

    nodes = _background_and_tap_notification(phone, 1, "S25-T3")
    _assert_locked_in_app(nodes, "S25-T3")
    assert not has_desc(nodes, "horizon_chat_screen"), nodes
    assert not _has_any_desc(nodes, "horizon_surface_s2"), nodes

    # Tap never resolves/cancels pending or the notification.
    _wait_single_notification(phone, 1, timeout=5.0, label="S25-T3 locked")

    broadcast_auth_result(phone, "success")
    wait_chat_screen(phone, timeout=15.0)
    target_nodes = wait_deep_link_target(phone, "conv-2", "s2", timeout=15.0)
    assert conversation_item_selected(target_nodes, "conv-2"), (
        f"S25-T3: deep link did not select conv-2: "
        f"{[n.desc for n in target_nodes if n.desc][:40]!r}"
    )
    assert surface_open_present(target_nodes, "s2"), (
        "S25-T3: horizon_surface_s2 open not visible after deep link"
    )

    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and any(
                isinstance(it, dict) and it.get("promptId") == "p-s2"
                for it in b.get("pendingItems", [])
            )
        ),
        timeout=10.0,
        description="pending s2 still open after deep link",
    )
    assert body.get("pendingCount") == 1, body
    _wait_single_notification(phone, 1, timeout=5.0, label="S25-T3 unlocked")


def test_S25_T3_tap_while_locked_prompts_biometric_then_deep_links_to_item_contract_cancel_biometric_stays_locked_no_autonav(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    _prepare_deep_link_device(phone, repo_root, stack, token)

    nodes = _background_and_tap_notification(phone, 1, "S25-T3 cancel")
    _assert_locked_in_app(nodes, "S25-T3 cancel")

    broadcast_auth_result(phone, "cancel")
    time.sleep(0.8)
    cancelled_nodes = wait_locked_state(phone, timeout=8.0)
    _assert_locked_in_app(cancelled_nodes, "S25-T3 cancel after cancel")
    assert not _has_any_desc(cancelled_nodes, "horizon_surface_s2"), (
        "S25-T3 cancel: pending surface visible after cancelled biometric prompt"
    )

    broadcast_auth_result(phone, "success")
    wait_chat_screen(phone, timeout=15.0)
    nodes = wait_nodes(
        phone,
        lambda ns: (
            has_desc(ns, "horizon_message_msg-turn-marker")
            and conversation_item_selected(ns, "conv-1")
            and not _has_any_desc(ns, "horizon_surface_s2")
        ),
        timeout=15.0,
        description=(
            "ordinary unlock stays on conv-1 with marker message and no "
            "deep-link surface"
        ),
    )
    assert conversation_item_selected(nodes, "conv-1"), (
        "S25-T3 cancel: ordinary unlock did not stay on conv-1: "
        f"{[n.desc for n in nodes if 'horizon_conversation_item' in (n.desc or '')]!r}"
    )
    assert has_desc(nodes, "horizon_message_msg-turn-marker"), (
        "S25-T3 cancel: conv-1 marker message node missing after unlock"
    )
    assert not _has_any_desc(nodes, "horizon_surface_s2"), (
        "S25-T3 cancel: app auto-navigated to conv-2 pending surface after "
        "cancelled biometric prompt"
    )


# ---------------------------------------------------------------------------
# S25-T4 — pending banner on phone + tablet, tap target, permission rules
# ---------------------------------------------------------------------------


def test_S25_T4_banner_shows_pending_count_on_phone_and_tablet(
    phone, tablet, repo_root, pending_stack, pending_factory
) -> None:
    # Each device gets its own independent gateway/identity stack: the frozen
    # B004 contract allows one active binding per person/device, so asking one
    # gateway for two owner pairings is invalid (409 device_already_bound).
    phone_stack = pending_stack
    tablet_stack = pending_factory()

    for device, stack, owner_name in (
        (phone, phone_stack, "Owner phone"),
        (tablet, tablet_stack, "Owner tablet"),
    ):
        name = "phone" if device is phone else "tablet"
        label = f"S25-T4 {name}"

        owner = stack.pair_owner(owner_name)
        token = owner["token"]
        stack.create_conversations(token, ("conv-1", "conv-2"))
        _list_json(stack, token, f"{label} setup")

        boot_pending_app(device, repo_root, stack, token)
        time.sleep(1.0)

        # 1. 0 pending -> no banner, no dismiss control.
        nodes = dump_nodes(device)
        assert not has_pending_banner(nodes), (
            f"{label}: banner visible with 0 pending items: "
            f"{[n.desc for n in banner_nodes(nodes)]!r}"
        )
        assert not banner_dismiss_nodes(nodes), (
            f"{label}: dismiss control visible with 0 pending items"
        )

        # 2. Two pending -> banner shows count 2 with dismiss control.
        stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
        stack.send_trigger(token, "conv-2", TRIGGER_S2)
        body = stack.wait_list(
            token,
            lambda b: (
                b.get("pendingCount") == 2
                and len(b.get("pendingItems", [])) == 2
            ),
            timeout=10.0,
            description=f"{label}: two pending items across conv-1/conv-2",
        )
        _require_list_contract(body, label)

        nodes = wait_pending_banner_strict(device, 2, timeout=15.0)
        assert has_pending_banner(nodes), f"{label}: banner missing"
        assert banner_desc_matches(nodes, 2), (
            f"{label}: banner content-desc lacks {BANNER_DESC!r} + "
            "'You have 2 pending items'"
        )
        assert banner_text_matches(nodes, 2), (
            f"{label}: banner visible text lacks 'You have 2 pending items'"
        )
        assert banner_dismiss_nodes(nodes), (
            f"{label}: dismiss control {BANNER_DISMISS_DESC!r} missing"
        )

        # 3. Resolve p-approval-c1 elsewhere -> count 1 on that device.
        second = stack.client(token)
        stack.resolve_prompt(
            token, "conv-1", "p-approval-c1", 1, decision="deny", client=second
        )
        body = stack.wait_list(
            token,
            lambda b: b.get("pendingCount") == 1,
            timeout=10.0,
            description=f"{label}: one pending item after resolving conv-1 approval",
        )
        _require_list_contract(body, label)
        nodes = wait_pending_banner_strict(device, 1, timeout=15.0)
        assert banner_desc_matches(nodes, 1), (
            f"{label}: banner content-desc did not update to count 1"
        )
        assert banner_text_matches(nodes, 1), (
            f"{label}: banner visible text did not update to count 1"
        )
        assert banner_dismiss_nodes(nodes), (
            f"{label}: dismiss control missing after count update"
        )

        # 4. Resolve p-s2 -> 0 pending -> banner and dismiss control gone.
        stack.resolve_prompt(
            token, "conv-2", "p-s2", 1, decision="deny", client=second
        )
        body = stack.wait_list(
            token,
            lambda b: (
                b.get("pendingCount") == 0 and b.get("pendingItems") == []
            ),
            timeout=10.0,
            description=f"{label}: no pending items after resolving all",
        )
        _require_list_contract(body, label)
        nodes = wait_pending_banner_gone(device, timeout=15.0)
        assert not has_pending_banner(nodes), (
            f"{label}: banner still visible with 0 pending items"
        )
        assert not banner_dismiss_nodes(nodes), (
            f"{label}: dismiss control still visible with 0 pending items"
        )

        second.close()
        device.force_stop()


def test_S25_T4_banner_shows_pending_count_on_phone_and_tablet_contract_banner_tap_selects_oldest_pending(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2", "conv-3"))
    _list_json(stack, token, "S25-T4 tap")

    boot_pending_app(phone, repo_root, stack, token)
    stack.send_trigger(token, "conv-1", TRIGGER_MARKER)
    wait_desc(phone, "horizon_message_msg-turn-marker", timeout=15.0)
    wait_conversation_selected(phone, "conv-1", timeout=10.0)

    # Oldest pending item in conv-2, then a newer one in conv-3.
    stack.send_trigger(token, "conv-2", TRIGGER_S2)
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and any(
                isinstance(it, dict) and it.get("promptId") == "p-s2"
                for it in b.get("pendingItems", [])
            )
        ),
        timeout=10.0,
        description="older pending item s2 in conv-2",
    )
    stack.send_trigger(token, "conv-3", TRIGGER_S3)
    body = stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 2
            and len(b.get("pendingItems", [])) == 2
        ),
        timeout=10.0,
        description="two pending items (conv-2 then conv-3)",
    )
    items = body.get("pendingItems", [])
    assert items[0].get("conversationId") == "conv-2", items
    assert items[0].get("promptId") == "p-s2", items
    _assert_oldest_first(items, "S25-T4 tap")

    wait_pending_banner_strict(phone, 2, timeout=15.0)
    before_nodes = dump_nodes(phone)
    assert conversation_item_selected(before_nodes, "conv-1"), (
        "S25-T4 tap: conv-1 should still be selected before tapping banner"
    )

    tap_pending_banner(phone)
    nodes = wait_deep_link_target(phone, "conv-2", "s2", timeout=15.0)
    assert conversation_item_selected(nodes, "conv-2"), (
        f"S25-T4 tap: banner did not select oldest pending conversation "
        f"conv-2: {[n.desc for n in nodes if 'horizon_conversation_item' in (n.desc or '')]!r}"
    )
    assert surface_open_present(nodes, "s2"), (
        "S25-T4 tap: horizon_surface_s2 open not visible after banner tap"
    )


def test_S25_T4_banner_shows_pending_count_on_phone_and_tablet_contract_permission_denied_banner_reask_once_per_launch(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T4 permission")

    boot_pending_app(
        phone, repo_root, stack, token, grant=False, clear=True, revoke=True
    )
    time.sleep(0.5)

    # First NEW pending item -> system permission dialog once, deny it.
    stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
    wait_permission_dialog(phone, timeout=15.0)
    deny_permission_dialog(phone, timeout=5.0)
    time.sleep(0.8)
    assert app_alive(phone), (
        "S25-T4 permission: app died after denying POST_NOTIFICATIONS"
    )
    assert app_notifications(phone) == [], (
        f"S25-T4 permission: notification posted despite denied permission: "
        f"{app_notifications(phone)!r}"
    )
    wait_no_app_notification(phone, timeout=3.0)
    wait_pending_banner_strict(phone, 1, timeout=15.0)
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 1,
        timeout=10.0,
        description="one pending item after permission denial",
    )

    # Second NEW pending item in the SAME launch -> no dialog re-ask.
    stack.send_trigger(token, "conv-1", TRIGGER_FORM_C1)
    stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 2,
        timeout=10.0,
        description="two pending items in same launch",
    )
    assert_no_permission_dialog(phone, duration=3.0)
    assert app_alive(phone), (
        "S25-T4 permission: app died after second pending item"
    )
    assert app_notifications(phone) == [], (
        f"S25-T4 permission: notification posted with permission denied: "
        f"{app_notifications(phone)!r}"
    )
    wait_pending_banner_strict(phone, 2, timeout=15.0)

    # Next launch may ask once on the next NEW pending item (not at launch
    # for the items that were already pending).
    relaunch_to_chat(phone)
    time.sleep(0.6)
    assert_no_permission_dialog(phone, duration=1.5)
    stack.send_trigger(token, "conv-2", TRIGGER_APPROVAL_C2)
    wait_permission_dialog(phone, timeout=15.0)
    deny_permission_dialog(phone, timeout=5.0)
    time.sleep(0.8)
    assert_no_permission_dialog(phone, duration=3.0)
    assert app_alive(phone), (
        "S25-T4 permission: app died after relaunch permission denial"
    )
    assert app_notifications(phone) == [], (
        f"S25-T4 permission: notification posted after relaunch denial: "
        f"{app_notifications(phone)!r}"
    )
    wait_pending_banner_strict(phone, 3, timeout=15.0)
    body = stack.wait_list(
        token,
        lambda b: b.get("pendingCount") == 3,
        timeout=10.0,
        description="three pending items after relaunch",
    )
    assert body.get("pendingCount") == 3, body


# ---------------------------------------------------------------------------
# S25-T5 — banner dismiss is ephemeral; pending stays intact
# ---------------------------------------------------------------------------


def test_S25_T5_dismiss_banner_hides_temporarily_pending_intact(
    phone, repo_root, pending_stack
) -> None:
    stack = pending_stack
    owner = stack.pair_owner("Owner phone")
    token = owner["token"]
    stack.create_conversations(token, ("conv-1", "conv-2"))
    _list_json(stack, token, "S25-T5")

    boot_pending_app(phone, repo_root, stack, token)
    time.sleep(0.5)

    stack.send_trigger(token, "conv-1", TRIGGER_APPROVAL_C1)
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 1
            and any(
                isinstance(it, dict) and it.get("promptId") == "p-approval-c1"
                for it in b.get("pendingItems", [])
            )
        ),
        timeout=10.0,
        description="approval pending in conv-1",
    )
    wait_surface_open(phone, "s-approval-c1", timeout=15.0)

    stack.send_trigger(token, "conv-2", TRIGGER_S2)
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 2
            and len(b.get("pendingItems", [])) == 2
        ),
        timeout=10.0,
        description="two pending items (conv-1 and conv-2)",
    )
    wait_pending_banner_strict(phone, 2, timeout=15.0)
    _wait_single_notification(phone, 2, timeout=10.0, label="S25-T5")

    tap_pending_banner_dismiss(phone)
    wait_pending_banner_gone(phone, timeout=3.0)
    after_dismiss = dump_nodes(phone)
    assert not has_pending_banner(after_dismiss), (
        "S25-T5: banner still visible after dismiss"
    )
    assert not banner_dismiss_nodes(after_dismiss), (
        "S25-T5: banner dismiss control still visible after dismiss"
    )

    # Pending item is still open in the selected thread, gateway, notification.
    nodes = wait_surface_open(phone, "s-approval-c1", timeout=10.0)
    assert surface_open_present(nodes, "s-approval-c1"), (
        "S25-T5: conv-1 pending surface no longer open after dismiss"
    )
    body = _list_json(stack, token, "S25-T5 after dismiss")
    assert body.get("pendingCount") == 2, body
    assert len(body.get("pendingItems", [])) == 2, body
    _wait_single_notification(phone, 2, timeout=10.0, label="S25-T5 after dismiss")

    # Conversation switch must NOT make the banner reappear.
    tap_desc(phone, "horizon_conversation_item_conv-2", timeout=10.0)
    wait_conversation_selected(phone, "conv-2", timeout=10.0)
    wait_surface_open(phone, "s2", timeout=15.0)
    assert_banner_stays_hidden(phone, duration=1.2)
    tap_desc(phone, "horizon_conversation_item_conv-1", timeout=10.0)
    wait_conversation_selected(phone, "conv-1", timeout=10.0)
    wait_surface_open(phone, "s-approval-c1", timeout=15.0)
    assert_banner_stays_hidden(phone, duration=1.2)

    # New third pending item -> banner reappears with count 3.
    stack.send_trigger(token, "conv-2", TRIGGER_FORM_C1)
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 3
            and len(b.get("pendingItems", [])) == 3
        ),
        timeout=10.0,
        description="three pending items after new trigger",
    )
    wait_pending_banner_strict(phone, 3, timeout=15.0)
    tap_pending_banner_dismiss(phone)
    wait_pending_banner_gone(phone, timeout=3.0)

    # Resolve one elsewhere -> banner reappears with count 2; resolved card
    # changes while the remaining pending item stays pending.
    second = stack.client(token)
    stack.resolve_prompt(
        token, "conv-1", "p-approval-c1", 1, decision="deny", client=second
    )
    stack.wait_list(
        token,
        lambda b: (
            b.get("pendingCount") == 2
            and len(b.get("pendingItems", [])) == 2
            and not any(
                isinstance(it, dict) and it.get("promptId") == "p-approval-c1"
                for it in b.get("pendingItems", [])
            )
        ),
        timeout=10.0,
        description="approval resolved with two pending items remaining",
    )
    wait_pending_banner_strict(phone, 2, timeout=15.0)
    _wait_single_notification(phone, 2, timeout=10.0, label="S25-T5 after resolve")

    settled_nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_surface_s-approval-c1 settled"),
        timeout=15.0,
        description="conv-1 approval card settled after resolve",
    )
    assert not surface_open_present(settled_nodes, "s-approval-c1"), (
        "S25-T5: resolved conv-1 approval surface is still marked open"
    )

    tap_desc(phone, "horizon_conversation_item_conv-2", timeout=10.0)
    wait_conversation_selected(phone, "conv-2", timeout=10.0)
    remaining_nodes = wait_surface_open(phone, "s2", timeout=15.0)
    assert surface_open_present(remaining_nodes, "s2"), (
        "S25-T5: remaining pending surface s2 in conv-2 is no longer open"
    )
    final = _list_json(stack, token, "S25-T5 final")
    assert final.get("pendingCount") == 2, final
