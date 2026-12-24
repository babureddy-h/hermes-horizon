"""S23 — approval routing by person and D6 owner-only enforcement (API + UI)."""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timezone

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    approval_surface,
    fixture,
    surface_commit,
    turn,
    turn_complete,
)
from helpers.b003_ui import dump_nodes, has_desc, wait_nodes
from helpers.b004_ui import (
    assert_no_owner_ui,
    boot_identity_app,
    lockout_text,
    send_message,
    wait_identity_tag,
)


# ---------------------------------------------------------------------------
# Fixture (B003 schema + additive ownerOnly / actionClass)
# ---------------------------------------------------------------------------


def _s23_fixture() -> dict:
    def approval_turn(trigger: str, turn_id: str, sid: str, prompt_id: str,
                      title: str = "Approve transfer?", details: str = "Send 25 EUR"):
        return turn(
            trigger,
            [
                surface_commit(
                    sid,
                    approval_surface(
                        sid,
                        prompt_id=prompt_id,
                        title=title,
                        details=details,
                    ),
                    1,
                ),
                turn_complete(),
            ],
            turn_id,
            message_id=f"msg-{turn_id}",
        )

    turns = [
        approval_turn("raise_b_approval", "turn-b-approval", "s-b", "p-b"),
        approval_turn("raise_owner_approval", "turn-o-approval", "s-o", "p-o"),
        approval_turn(
            "raise_owner_only_money", "turn-money", "s-money", "p-money"
        ),
        approval_turn(
            "raise_owner_only_deny",
            "turn-owner-deny",
            "s-owner-deny",
            "p-owner-deny",
        ),
        approval_turn(
            "raise_owner_only_money_owner",
            "turn-money-owner",
            "s-money-owner",
            "p-money-owner",
        ),
        approval_turn(
            "raise_unregistered_money",
            "turn-unreg-money",
            "s-unreg-money",
            "p-unreg-money",
        ),
        approval_turn(
            "raise_unregistered_other",
            "turn-unreg-other",
            "s-unreg-other",
            "p-unreg-other",
        ),
        approval_turn(
            "raise_unregistered_egress",
            "turn-unreg-egress",
            "s-unreg-egress",
            "p-unreg-egress",
        ),
        approval_turn(
            "raise_unregistered_security",
            "turn-unreg-security",
            "s-unreg-security",
            "p-unreg-security",
        ),
    ]
    prompts = {
        "p-b": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-b"],
        },
        "p-o": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-o"],
        },
        "p-money": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-money"],
            "ownerOnly": True,
            "actionClass": "money",
        },
        "p-owner-deny": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-owner-deny"],
            "ownerOnly": True,
            "actionClass": "money",
        },
        "p-money-owner": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-money-owner"],
            "ownerOnly": True,
            "actionClass": "money",
        },
        "p-unreg-money": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-unreg-money"],
            "actionClass": "money",
        },
        "p-unreg-other": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-unreg-other"],
            "actionClass": "other",
        },
        "p-unreg-egress": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-unreg-egress"],
            "actionClass": "egress",
        },
        "p-unreg-security": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-unreg-security"],
            "actionClass": "security",
        },
    }
    return fixture(conversations=[], turns=turns, prompts=prompts)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _detail_dict(resp, label: str) -> dict:
    body = resp.json()
    detail = body.get("detail")
    assert isinstance(detail, dict), (
        f"{label}: error body must be {{'detail': {{'code','message'}}}}: "
        f"{body!r}"
    )
    assert isinstance(detail.get("code"), str), detail
    assert isinstance(detail.get("message"), str), detail
    return detail


def _assert_owner_only_403(resp, label: str) -> dict:
    assert resp.status_code == 403, (
        f"{label}: expected 403 owner_only, got {resp.status_code}: "
        f"{resp.text[:400]}"
    )
    detail = _detail_dict(resp, label)
    assert detail.get("code") == "owner_only", detail
    message = detail.get("message", "")
    assert "owner-only" in message.lower(), (
        f"{label}: message must say owner-only: {message!r}"
    )
    return detail


def _create_conversation(stack, token: str, cid: str, title: str) -> dict:
    with stack.client(token) as client:
        resp = client.post(
            "/v1/conversations",
            json={"conversationId": cid, "title": title},
        )
    assert resp.status_code == 201, (
        f"POST /v1/conversations expected 201, got {resp.status_code}: "
        f"{resp.text[:400]}"
    )
    return resp.json()


def _pair_secondary(stack, label: str, device_name: str) -> dict:
    invite = stack.issue_invite(label, device_name=device_name)
    redeemed = stack.redeem(invite["code"], device_name)
    assert redeemed.status_code == 201, (
        f"invite redeem for {label} expected 201, got {redeemed.status_code}: "
        f"{redeemed.text[:400]}"
    )
    return redeemed.json()


def _send_trigger(stack, token: str, cid: str, text: str):
    key = "cm-" + secrets.token_hex(6)
    body = {
        "clientMsgId": key,
        "text": text,
        "queuedAt": datetime.now(timezone.utc).isoformat(),
    }
    with stack.client(token) as client:
        resp = client.post(
            f"/v1/conversations/{cid}/messages",
            json=body,
            headers={"Idempotency-Key": key},
        )
    assert resp.status_code == 202, (
        f"POST message {text!r} expected 202, got {resp.status_code}: "
        f"{resp.text[:400]}"
    )
    return resp


def _post_decision(stack, token: str, cid: str, pid: str, decision: str):
    key = f"resp-{pid}-{secrets.token_hex(4)}"
    body = {
        "clientMsgId": key,
        "promptRevision": 1,
        "answer": {"kind": "decision", "decision": decision},
    }
    with stack.client(token) as client:
        return client.post(
            f"/v1/conversations/{cid}/prompts/{pid}/responses",
            json=body,
            headers={"Idempotency-Key": key},
        )


def _wait_snapshot(
    stack,
    token: str,
    cid: str,
    predicate,
    timeout: float = 10.0,
    description: str = "snapshot",
) -> dict:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        with stack.client(token) as client:
            resp = client.get(f"/v1/conversations/{cid}")
        if resp.status_code == 200:
            last = resp.json()
            if predicate(last):
                return last
        time.sleep(0.2)
    raise HarnessError(
        f"timed out after {timeout:.1f}s waiting for {description} on {cid}; "
        f"last snapshot: {last!r}"
    )


def _wait_effects(stack, predicate, timeout: float = 10.0,
                  description: str = "effects") -> list:
    deadline = time.monotonic() + timeout
    last = []
    while time.monotonic() < deadline:
        last = stack.effects()
        if predicate(last):
            return last
        time.sleep(0.2)
    raise HarnessError(
        f"timed out after {timeout:.1f}s waiting for {description}; "
        f"effects: {last!r}"
    )


def _prompt_state(snapshot: dict, pid: str):
    for state in snapshot.get("promptStates", []):
        if state.get("promptId") == pid:
            return state
    return None


def _action_names(effect: dict) -> set:
    names = set()
    for key in ("action", "name", "gatedAction"):
        value = effect.get(key)
        if isinstance(value, str) and value:
            names.add(value)
    for key in ("actions", "gatedActions"):
        value = effect.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    names.add(item)
    return names


def _protected_actions(stack, action=None) -> list:
    out = [
        e for e in stack.effects() if e.get("effect") == "protected_action"
    ]
    if action is None:
        return out
    return [e for e in out if action in _action_names(e)]


def _prompt_responses(stack, pid: str) -> list:
    return [
        e
        for e in stack.effects()
        if e.get("effect") == "prompt_response" and e.get("promptId") == pid
    ]


def _surface_commit_for(reader, sid: str, prompt_id: str, timeout: float = 10.0):
    def predicate(rec) -> bool:
        data = rec.get("data")
        if not isinstance(data, dict) or data.get("type") != "surface_commit":
            return False
        payload = data.get("payload") or {}
        surface = payload.get("surface") or {}
        sid_val = (
            data.get("surfaceId")
            or payload.get("surfaceId")
            or surface.get("surfaceId")
        )
        pid_val = (
            data.get("promptId")
            or payload.get("promptId")
            or surface.get("promptId")
        )
        return sid_val == sid and pid_val == prompt_id

    return reader.wait_for_record(predicate, timeout=timeout)


def _assert_no_events_mentioning(reader, needles, wait_seconds: float = 2.5) -> None:
    time.sleep(wait_seconds)
    blob = json.dumps(reader.records())
    for needle in needles:
        assert needle not in blob, (
            f"SSE stream received another person's approval content "
            f"({needle!r}): {blob[:1200]}"
        )


def _assert_sse_rejected(stack, cid: str, token: str, label: str) -> None:
    reader = stack.open_sse(cid, token)
    try:
        status = reader.wait_opened(timeout=5.0)
        assert status in (403, 404), (
            f"{label}: cross-person SSE expected 403/404, got {status}: "
            f"{reader.body_text[:300]}"
        )
        assert status != 200
    finally:
        reader.close()


def _open_ok_stream(stack, cid: str, token: str, label: str):
    reader = stack.open_sse(cid, token)
    status = reader.wait_opened(timeout=5.0)
    assert status == 200, (
        f"{label}: SSE expected 200, got {status}: {reader.body_text[:300]}"
    )
    return reader


# ---------------------------------------------------------------------------
# S23-T1
# ---------------------------------------------------------------------------


def test_S23_T1_secondary_approval_routes_only_to_secondary(
    identity_factory,
) -> None:
    stack = identity_factory(_s23_fixture())
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    _create_conversation(stack, owner["token"], "conv-owner", "Owner main")
    _create_conversation(stack, b["token"], "conv-b", "B main")

    b_reader = _open_ok_stream(stack, "conv-b", b["token"], "S23-T1 B")
    o_reader = _open_ok_stream(
        stack, "conv-owner", owner["token"], "S23-T1 owner"
    )
    try:
        _assert_sse_rejected(
            stack, "conv-owner", b["token"], "S23-T1 B on owner conv"
        )
        _assert_sse_rejected(
            stack, "conv-b", owner["token"], "S23-T1 owner on B conv"
        )

        _send_trigger(stack, b["token"], "conv-b", "raise_b_approval")

        rec = _surface_commit_for(b_reader, "s-b", "p-b", timeout=10.0)
        data = rec["data"]
        payload = data.get("payload") or {}
        assert payload.get("personId") == b["personId"], (
            f"S23-T1: surface_commit payload must carry the conversation's "
            f"personId {b['personId']!r}: payload={payload!r}"
        )

        snap_b = _wait_snapshot(
            stack,
            b["token"],
            "conv-b",
            lambda s: (_prompt_state(s, "p-b") or {}).get("status") == "open",
            timeout=10.0,
            description="p-b open for secondary",
        )
        assert snap_b.get("personId") == b["personId"], snap_b.get("personId")
        pstate_b = _prompt_state(snap_b, "p-b")
        assert pstate_b is not None, snap_b
        assert pstate_b.get("personId") == b["personId"], pstate_b
        assert snap_b.get("pendingCount") == 1, snap_b

        _assert_no_events_mentioning(
            o_reader,
            ("s-b", "p-b", "raise_b_approval"),
            wait_seconds=2.5,
        )

        # Owner cannot touch B's conversation.
        with stack.client(owner["token"]) as client:
            cross_snap = client.get("/v1/conversations/conv-b")
        cross_resp = _post_decision(
            stack, owner["token"], "conv-b", "p-b", "approve"
        )
        assert cross_snap.status_code in (403, 404), (
            f"S23-T1: owner GET conv-b expected 403/404, got "
            f"{cross_snap.status_code}"
        )
        assert cross_resp.status_code in (403, 404), (
            f"S23-T1: owner prompt response on conv-b expected 403/404, got "
            f"{cross_resp.status_code}"
        )
        _assert_sse_rejected(
            stack, "conv-b", owner["token"], "S23-T1 owner re-check conv-b"
        )

        # Owner's own conversation remains unaffected.
        with stack.client(owner["token"]) as client:
            owner_snap_resp = client.get("/v1/conversations/conv-owner")
        assert owner_snap_resp.status_code == 200, owner_snap_resp.status_code
        owner_snap = owner_snap_resp.json()
        assert owner_snap.get("personId") == owner["personId"], owner_snap
        assert not any(
            p.get("promptId") == "p-b"
            for p in owner_snap.get("promptStates", [])
        ), owner_snap.get("promptStates")
        assert owner_snap.get("pendingCount") == 0, owner_snap

        # No audit or effect leaks B's pending approval to the owner.
        audit_text = json.dumps(stack.audit_entries())
        assert "p-b" not in audit_text and "s-b" not in audit_text, (
            "S23-T1: B's approval identifiers appeared in the audit log"
        )
        effects = stack.effects()
        assert not [
            e for e in effects if e.get("effect") == "protected_action"
        ], f"S23-T1: protected_action fired before any approval: {effects!r}"
        assert not [
            e
            for e in effects
            if e.get("effect") == "prompt_response" and e.get("promptId") == "p-b"
        ], f"S23-T1: unexpected prompt_response for p-b: {effects!r}"
    finally:
        b_reader.close()
        o_reader.close()


# ---------------------------------------------------------------------------
# S23-T2
# ---------------------------------------------------------------------------


def test_S23_T2_owner_approval_routes_only_to_owner(
    identity_factory,
) -> None:
    stack = identity_factory(_s23_fixture())
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    _create_conversation(stack, owner["token"], "conv-owner", "Owner main")
    _create_conversation(stack, b["token"], "conv-b", "B main")

    o_reader = _open_ok_stream(
        stack, "conv-owner", owner["token"], "S23-T2 owner"
    )
    b_reader = _open_ok_stream(stack, "conv-b", b["token"], "S23-T2 B")
    try:
        _assert_sse_rejected(
            stack, "conv-owner", b["token"], "S23-T2 B on owner conv"
        )
        _assert_sse_rejected(
            stack, "conv-b", owner["token"], "S23-T2 owner on B conv"
        )

        _send_trigger(stack, owner["token"], "conv-owner", "raise_owner_approval")

        rec = _surface_commit_for(o_reader, "s-o", "p-o", timeout=10.0)
        data = rec["data"]
        payload = data.get("payload") or {}
        assert payload.get("personId") == owner["personId"], (
            f"S23-T2: surface_commit payload must carry the owner personId "
            f"{owner['personId']!r}: payload={payload!r}"
        )

        snap_o = _wait_snapshot(
            stack,
            owner["token"],
            "conv-owner",
            lambda s: (_prompt_state(s, "p-o") or {}).get("status") == "open",
            timeout=10.0,
            description="p-o open for owner",
        )
        assert snap_o.get("personId") == owner["personId"], snap_o
        pstate_o = _prompt_state(snap_o, "p-o")
        assert pstate_o is not None, snap_o
        assert pstate_o.get("personId") == owner["personId"], pstate_o
        assert snap_o.get("pendingCount") == 1, snap_o

        _assert_no_events_mentioning(
            b_reader,
            ("s-o", "p-o", "raise_owner_approval"),
            wait_seconds=2.5,
        )

        # Secondary cannot touch the owner's conversation.
        with stack.client(b["token"]) as client:
            cross_snap = client.get("/v1/conversations/conv-owner")
        assert cross_snap.status_code in (403, 404), (
            f"S23-T2: B GET conv-owner expected 403/404, got "
            f"{cross_snap.status_code}"
        )
        cross_prompt = _post_decision(
            stack, b["token"], "conv-owner", "p-o", "approve"
        )
        assert cross_prompt.status_code in (403, 404), (
            f"S23-T2: B prompt response on conv-owner expected 403/404, got "
            f"{cross_prompt.status_code}"
        )
        _assert_sse_rejected(
            stack, "conv-owner", b["token"], "S23-T2 B re-check conv-owner"
        )

        # B's own conversation remains unaffected.
        with stack.client(b["token"]) as client:
            b_snap_resp = client.get("/v1/conversations/conv-b")
        assert b_snap_resp.status_code == 200, b_snap_resp.status_code
        b_snap = b_snap_resp.json()
        assert b_snap.get("personId") == b["personId"], b_snap
        assert not any(
            p.get("promptId") == "p-o"
            for p in b_snap.get("promptStates", [])
        ), b_snap.get("promptStates")
        assert b_snap.get("pendingCount") == 0, b_snap

        audit_text = json.dumps(stack.audit_entries())
        assert "p-o" not in audit_text and "s-o" not in audit_text, (
            "S23-T2: owner's approval identifiers appeared in the audit log"
        )
        effects = stack.effects()
        assert not [
            e for e in effects if e.get("effect") == "protected_action"
        ], f"S23-T2: protected_action fired before any approval: {effects!r}"
        assert not [
            e
            for e in effects
            if e.get("effect") == "prompt_response" and e.get("promptId") == "p-o"
        ], f"S23-T2: unexpected prompt_response for p-o: {effects!r}"
    finally:
        o_reader.close()
        b_reader.close()


# ---------------------------------------------------------------------------
# S23-T3
# ---------------------------------------------------------------------------


def test_S23_T3_secondary_owner_only_action_403_mobile_omits_controls(
    phone, repo_root, identity_factory
) -> None:
    # --- Gateway contract --------------------------------------------------
    stack = identity_factory(_s23_fixture())
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    _create_conversation(stack, owner["token"], "conv-owner", "Owner main")
    _create_conversation(stack, b["token"], "conv-b", "B main")

    # 1) SECONDARY approve on an ownerOnly prompt -> 403 owner_only.
    _send_trigger(stack, b["token"], "conv-b", "raise_owner_only_money")
    snap_b = _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-money") or {}).get("status") == "open",
        timeout=10.0,
        description="p-money open for secondary",
    )
    assert snap_b.get("personId") == b["personId"], snap_b
    pstate = _prompt_state(snap_b, "p-money")
    assert pstate is not None and pstate.get("personId") == b["personId"], pstate
    pending_before = snap_b.get("pendingCount")
    assert pending_before == 1, snap_b

    approve = _post_decision(stack, b["token"], "conv-b", "p-money", "approve")
    _assert_owner_only_403(approve, "S23-T3 B approve p-money")
    time.sleep(0.4)
    assert not _protected_actions(stack), (
        f"S23-T3: rejected ownerOnly approve produced protected_action: "
        f"{stack.effects()!r}"
    )
    assert not _protected_actions(stack, "protected-action-money"), (
        f"S23-T3: protected-action-money ran for rejected approve: "
        f"{stack.effects()!r}"
    )
    assert not _prompt_responses(stack, "p-money"), stack.effects()
    snap_after = _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-money") or {}).get("status") == "open"
        and s.get("pendingCount") == pending_before,
        timeout=10.0,
        description="p-money still open with unchanged pendingCount",
    )
    pstate_after = _prompt_state(snap_after, "p-money")
    assert pstate_after is not None and pstate_after.get("status") == "open"
    assert pstate_after.get("settlement") is None, pstate_after
    assert snap_after.get("pendingCount") == pending_before, snap_after

    # 2) SECONDARY deny on a fresh ownerOnly prompt is allowed.
    _send_trigger(stack, b["token"], "conv-b", "raise_owner_only_deny")
    _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-owner-deny") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-owner-deny open for secondary",
    )
    deny = _post_decision(stack, b["token"], "conv-b", "p-owner-deny", "deny")
    assert deny.status_code == 200, (
        f"S23-T3: SECONDARY deny on ownerOnly prompt expected 200, got "
        f"{deny.status_code}: {deny.text[:400]}"
    )
    assert deny.json().get("status") == "settled", deny.json()
    _wait_effects(
        stack,
        lambda effs: any(
            e.get("effect") == "prompt_response"
            and e.get("promptId") == "p-owner-deny"
            for e in effs
        ),
        timeout=10.0,
        description="prompt_response p-owner-deny",
    )
    assert not _protected_actions(stack, "protected-action-owner-deny"), (
        f"S23-T3: deny on ownerOnly prompt ran a protected action: "
        f"{stack.effects()!r}"
    )

    # 3) OWNER approving their own ownerOnly prompt -> 200 + exactly one action.
    _send_trigger(
        stack, owner["token"], "conv-owner", "raise_owner_only_money_owner"
    )
    _wait_snapshot(
        stack,
        owner["token"],
        "conv-owner",
        lambda s: (_prompt_state(s, "p-money-owner") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-money-owner open for owner",
    )
    owner_approve = _post_decision(
        stack, owner["token"], "conv-owner", "p-money-owner", "approve"
    )
    assert owner_approve.status_code == 200, (
        f"S23-T3: OWNER approve on ownerOnly prompt expected 200, got "
        f"{owner_approve.status_code}: {owner_approve.text[:400]}"
    )
    assert owner_approve.json().get("status") == "settled", owner_approve.json()
    _wait_effects(
        stack,
        lambda effs: any(
            e.get("effect") == "protected_action"
            and "protected-action-money-owner" in _action_names(e)
            for e in effs
        ),
        timeout=10.0,
        description="protected-action-money-owner effect",
    )
    assert len(_protected_actions(stack, "protected-action-money-owner")) == 1, (
        f"S23-T3: expected exactly one protected-action-money-owner: "
        f"{stack.effects()!r}"
    )
    assert len(_protected_actions(stack)) == 1, stack.effects()
    _wait_snapshot(
        stack,
        owner["token"],
        "conv-owner",
        lambda s: (_prompt_state(s, "p-money-owner") or {}).get("status")
        == "settled"
        and s.get("pendingCount") == 0,
        timeout=10.0,
        description="p-money-owner settled",
    )

    # 4) Unregistered `money` (no explicit ownerOnly) defaults to owner-only.
    _send_trigger(stack, b["token"], "conv-b", "raise_unregistered_money")
    snap_unreg = _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-unreg-money") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-unreg-money open for secondary",
    )
    pending_unreg = snap_unreg.get("pendingCount")
    assert pending_unreg >= 1, snap_unreg
    unreg = _post_decision(
        stack, b["token"], "conv-b", "p-unreg-money", "approve"
    )
    _assert_owner_only_403(unreg, "S23-T3 B approve p-unreg-money")
    time.sleep(0.4)
    assert not _protected_actions(stack, "protected-action-unreg-money"), (
        f"S23-T3: rejected unregistered money action ran protected_action: "
        f"{stack.effects()!r}"
    )
    snap_unreg_after = _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-unreg-money") or {}).get("status")
        == "open"
        and s.get("pendingCount") == pending_unreg,
        timeout=10.0,
        description="p-unreg-money still open",
    )
    assert _prompt_state(snap_unreg_after, "p-unreg-money") is not None

    # 5) Unregistered `other` (no ownerOnly) allows SECONDARY approve.
    _send_trigger(stack, b["token"], "conv-b", "raise_unregistered_other")
    _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-unreg-other") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-unreg-other open for secondary",
    )
    other = _post_decision(
        stack, b["token"], "conv-b", "p-unreg-other", "approve"
    )
    assert other.status_code == 200, (
        f"S23-T3: SECONDARY approve on actionClass=other expected 200, got "
        f"{other.status_code}: {other.text[:400]}"
    )
    assert other.json().get("status") == "settled", other.json()
    _wait_effects(
        stack,
        lambda effs: any(
            e.get("effect") == "prompt_response"
            and e.get("promptId") == "p-unreg-other"
            for e in effs
        )
        and any(
            e.get("effect") == "protected_action"
            and "protected-action-unreg-other" in _action_names(e)
            for e in effs
        ),
        timeout=10.0,
        description="p-unreg-other response and protected action",
    )
    assert len(_protected_actions(stack, "protected-action-unreg-other")) == 1, (
        stack.effects()
    )
    _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-unreg-other") or {}).get("status")
        == "settled",
        timeout=10.0,
        description="p-unreg-other settled",
    )

    # Overall effect accounting: only the owner's approval and the other-class
    # approval ran protected actions; ownerOnly/secondary attempts did not.
    executed = set()
    for effect in _protected_actions(stack):
        executed |= _action_names(effect)
    assert "protected-action-money-owner" in executed, stack.effects()
    assert "protected-action-unreg-other" in executed, stack.effects()
    for forbidden in (
        "protected-action-money",
        "protected-action-owner-deny",
        "protected-action-unreg-money",
    ):
        assert forbidden not in executed, (
            f"S23-T3: forbidden protected action {forbidden!r} executed: "
            f"{stack.effects()!r}"
        )

    final_b = _wait_snapshot(
        stack,
        b["token"],
        "conv-b",
        lambda s: (_prompt_state(s, "p-money") or {}).get("status") == "open",
        timeout=10.0,
        description="p-money still open at end",
    )
    final_p = _prompt_state(final_b, "p-money")
    assert final_p is not None and final_p.get("personId") == b["personId"]

    # --- Device: SECONDARY UI omits owner controls / approval controls -----
    dev_stack = identity_factory(_s23_fixture())
    dev_stack.pair_owner("Owner phone")
    dev_b = _pair_secondary(dev_stack, "Bea", "Pixel B")
    _create_conversation(dev_stack, dev_b["token"], "conv-1", "B main")

    session = boot_identity_app(phone, repo_root, dev_stack, dev_b["token"])
    wait_identity_tag(phone, dev_b["personId"], timeout=10.0)
    nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_chat_screen")
        and has_desc(ns, f"horizon_identity_{dev_b['personId']}")
        and has_desc(ns, "horizon_role_secondary"),
        timeout=10.0,
        description="secondary chat screen with identity tags",
    )
    assert has_desc(nodes, f"horizon_identity_{dev_b['personId']}")
    assert has_desc(nodes, "horizon_role_secondary")
    assert not has_desc(nodes, "horizon_role_owner"), (
        "S23-T3: secondary session exposed horizon_role_owner"
    )
    assert_no_owner_ui(nodes)

    send_message(session, "raise_owner_only_money")
    nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_restricted_s-money")
        and "owner-only" in lockout_text(ns).lower(),
        timeout=15.0,
        description="restricted ownerOnly surface for secondary",
    )
    assert has_desc(nodes, "horizon_restricted_s-money")
    assert "owner-only" in lockout_text(nodes).lower(), (
        "S23-T3: restricted surface must show owner-only text: "
        f"{lockout_text(nodes)!r}"
    )
    assert not has_desc(nodes, "horizon_approval_s-money_approve"), (
        "S23-T3: ownerOnly surface exposed an Approve control to SECONDARY"
    )
    assert not has_desc(nodes, "horizon_approval_s-money_deny"), (
        "S23-T3: ownerOnly surface exposed a Deny control to SECONDARY"
    )
    assert_no_owner_ui(nodes)

    _wait_snapshot(
        dev_stack,
        dev_b["token"],
        "conv-1",
        lambda s: (_prompt_state(s, "p-money") or {}).get("status") == "open",
        timeout=10.0,
        description="p-money open for device secondary",
    )
    time.sleep(0.5)
    nodes_after = dump_nodes(phone)
    assert not has_desc(nodes_after, "horizon_approval_s-money_approve")
    assert not has_desc(nodes_after, "horizon_approval_s-money_deny")
    assert not _protected_actions(dev_stack), (
        f"S23-T3: restricted secondary surface produced protected_action: "
        f"{dev_stack.effects()!r}"
    )

    # Non-ownerOnly SECONDARY approvals still render normal controls.
    send_message(session, "raise_b_approval")
    nodes_normal = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_approval_s-b_approve")
        and has_desc(ns, "horizon_approval_s-b_deny"),
        timeout=15.0,
        description="normal secondary approval controls",
    )
    assert has_desc(nodes_normal, "horizon_approval_s-b_approve")
    assert has_desc(nodes_normal, "horizon_approval_s-b_deny")
    assert not _protected_actions(dev_stack)


def test_S23_T3_secondary_owner_only_action_403_mobile_omits_controls_contract(
    identity_factory,
) -> None:
    stack = identity_factory(_s23_fixture())
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    _create_conversation(stack, owner["token"], "conv-owner", "Owner main")
    _create_conversation(stack, b["token"], "conv-b", "B main")

    # Unregistered egress/security classes default to owner-only without an
    # explicit ownerOnly flag.
    for trigger, pid, action in (
        (
            "raise_unregistered_egress",
            "p-unreg-egress",
            "protected-action-unreg-egress",
        ),
        (
            "raise_unregistered_security",
            "p-unreg-security",
            "protected-action-unreg-security",
        ),
    ):
        _send_trigger(stack, b["token"], "conv-b", trigger)
        _wait_snapshot(
            stack,
            b["token"],
            "conv-b",
            lambda s, pid=pid: (_prompt_state(s, pid) or {}).get("status")
            == "open",
            timeout=10.0,
            description=f"{pid} open for secondary",
        )
        resp = _post_decision(stack, b["token"], "conv-b", pid, "approve")
        _assert_owner_only_403(resp, f"S23-T3 contract B approve {pid}")
        time.sleep(0.3)
        assert not _protected_actions(stack, action), (
            f"S23-T3 contract: rejected {pid} ran protected action: "
            f"{stack.effects()!r}"
        )
    assert not _protected_actions(stack), stack.effects()

    # B cannot approve the explicit ownerOnly prompt living in the owner's
    # conversation (cross-person scope).
    _send_trigger(
        stack, owner["token"], "conv-owner", "raise_owner_only_money_owner"
    )
    _wait_snapshot(
        stack,
        owner["token"],
        "conv-owner",
        lambda s: (_prompt_state(s, "p-money-owner") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-money-owner open for owner",
    )
    cross = _post_decision(
        stack, b["token"], "conv-owner", "p-money-owner", "approve"
    )
    assert cross.status_code in (403, 404), (
        f"S23-T3 contract: B approve on owner conversation expected 403/404, "
        f"got {cross.status_code}: {cross.text[:400]}"
    )
    time.sleep(0.3)
    assert not _protected_actions(stack), (
        f"S23-T3 contract: cross-person approve ran protected action: "
        f"{stack.effects()!r}"
    )
    snap = _wait_snapshot(
        stack,
        owner["token"],
        "conv-owner",
        lambda s: (_prompt_state(s, "p-money-owner") or {}).get("status")
        == "open",
        timeout=10.0,
        description="p-money-owner still open after cross attempt",
    )
    pstate = _prompt_state(snap, "p-money-owner")
    assert pstate is not None and pstate.get("personId") == owner["personId"]
