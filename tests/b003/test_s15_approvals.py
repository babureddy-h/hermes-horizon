"""S15 — approvals (binary, decided, durable, expiry) and clarification Other."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    approval_surface,
    clarification_surface,
    fixture,
    surface_commit,
    turn,
    turn_complete,
)
from helpers.b003_ui import find_desc, has_desc, texts_joined


def _wait_snapshot(gateway, cid, predicate, timeout=10.0, description="snapshot"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        resp = gateway.snapshot(cid)
        if resp.status_code == 200:
            last = resp.json()
            if predicate(last):
                return last
        time.sleep(0.2)
    raise HarnessError(
        f"timed out after {timeout:.0f}s waiting for {description} on {cid}; "
        f"last snapshot: {last!r}"
    )


def _wait_effects(gateway, predicate, timeout=10.0, description="effects"):
    deadline = time.monotonic() + timeout
    last = []
    while time.monotonic() < deadline:
        last = gateway.effects()
        if predicate(last):
            return last
        time.sleep(0.2)
    raise HarnessError(
        f"timed out after {timeout:.0f}s waiting for {description}; "
        f"effects: {last!r}"
    )


def _prompt_state(snapshot, pid):
    for state in snapshot.get("promptStates", []):
        if state.get("promptId") == pid:
            return state
    return None


def _surface_entry(snapshot, sid):
    for entry in snapshot.get("entries", []):
        if entry.get("kind") == "surface" and entry.get("id") == sid:
            return entry
    return None


def _prompt_responses(gateway, pid):
    return [
        e for e in gateway.effects()
        if e.get("effect") == "prompt_response" and e.get("promptId") == pid
    ]


def _protected_actions(gateway, action=None):
    out = [
        e for e in gateway.effects() if e.get("effect") == "protected_action"
    ]
    if action is None:
        return out
    return [
        e for e in out
        if e.get("action") == action or e.get("name") == action
    ]


def _inside_nodes(nodes, root_bounds):
    x1, y1, x2, y2 = root_bounds
    return [
        n for n in nodes
        if x1 <= n.center[0] <= x2 and y1 <= n.center[1] <= y2
    ]


def _approval_fixture(turns=None, prompts=None):
    base_turns = turns or [
        turn(
            "open_approval",
            [
                surface_commit(
                    "s1",
                    approval_surface(
                        "s1",
                        prompt_id="p1",
                        title="Approve payment?",
                        details="Send 20 EUR",
                    ),
                    1,
                ),
                turn_complete(),
            ],
            "turn-approval",
            message_id="msg-approval",
        )
    ]
    base_prompts = prompts or {
        "p1": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-1"],
        },
        "p2": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-2"],
        },
        "p3": {"kind": "clarification", "revision": 1},
    }
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=base_turns,
        prompts=base_prompts,
    )


def test_S15_T1_approval_card_binary_approve_deny_no_other(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_approval_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("open_approval")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 open"),
            timeout=15.0,
            description="approval surface s1 open",
        )
        approve = find_desc(nodes, "horizon_approval_s1_approve")
        deny = find_desc(nodes, "horizon_approval_s1_deny")
        assert approve, "S15-T1: approve control missing"
        assert deny, "S15-T1: deny control missing"
        assert approve[0].clickable is True, (
            f"S15-T1: approve not clickable: {approve[0]!r}"
        )
        assert deny[0].clickable is True, (
            f"S15-T1: deny not clickable: {deny[0]!r}"
        )

        assert not find_desc(nodes, "horizon_approval_s1_other"), (
            f"S15-T1: approval card exposes Other: "
            f"{find_desc(nodes, 'horizon_approval_s1_other')!r}"
        )
        assert not find_desc(nodes, "horizon_choice_s1_option_other"), (
            "S15-T1: approval card exposes choice Other"
        )
        bad_surface_tags = [
            n for n in find_desc(nodes, "horizon_surface_s1")
            if "field" in n.desc.lower() or "edit" in n.desc.lower()
        ]
        assert not bad_surface_tags, (
            f"S15-T1: approval surface exposes editable/field tag: "
            f"{bad_surface_tags!r}"
        )

        root = find_desc(nodes, "horizon_surface_s1 open")[0]
        inside = _inside_nodes(nodes, root.bounds)
        editable = [
            n for n in inside
            if "edittext" in n.cls.lower() or n.desc.endswith("_field")
        ]
        assert not editable, (
            f"S15-T1: editable text field inside approval surface: {editable!r}"
        )

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: s.get("pendingCount") == 1
            and (_prompt_state(s, "p1") or {}).get("status") == "open",
            timeout=10.0,
            description="pendingCount 1 and p1 open",
        )
        assert snap["pendingCount"] == 1, snap
        p1 = _prompt_state(snap, "p1")
        assert p1 is not None and p1.get("status") == "open", p1
    finally:
        gw.stop()


def test_S15_T2_approve_posts_decision_settles_card(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_approval_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("open_approval")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.tap_desc("horizon_approval_s1_approve")

        _wait_effects(
            gw,
            lambda effs: len(
                [
                    e for e in effs
                    if e.get("effect") == "prompt_response"
                    and e.get("promptId") == "p1"
                ]
            ) == 1
            and len(
                [
                    e for e in effs
                    if e.get("effect") == "protected_action"
                    and (
                        e.get("action") == "protected-action-1"
                        or e.get("name") == "protected-action-1"
                    )
                ]
            ) == 1,
            timeout=10.0,
            description="prompt_response p1 and protected_action 1",
        )
        assert len(_prompt_responses(gw, "p1")) == 1, gw.effects()
        assert len(_protected_actions(gw, "protected-action-1")) == 1, (
            gw.effects()
        )

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "settled"
            and s.get("pendingCount") == 0
            and (_surface_entry(s, "s1") or {}).get("status") == "settled",
            timeout=10.0,
            description="p1 and surface s1 settled",
        )
        assert (_prompt_state(snap, "p1") or {}).get("status") == "settled"
        assert snap["pendingCount"] == 0, snap
        assert (_surface_entry(snap, "s1") or {}).get("status") == "settled"

        def settled_ui(ns):
            if not has_desc(ns, "horizon_surface_s1 settled"):
                return False
            if find_desc(ns, "horizon_approval_s1_approve"):
                return False
            if find_desc(ns, "horizon_approval_s1_deny"):
                return False
            return "approved" in texts_joined(ns).lower()

        nodes = app.wait_nodes(
            settled_ui, timeout=15.0, description="settled approval card"
        )
        assert has_desc(nodes, "horizon_surface_s1 settled")
        assert not find_desc(nodes, "horizon_approval_s1_approve")
        assert not find_desc(nodes, "horizon_approval_s1_deny")

        root = find_desc(nodes, "horizon_surface_s1 settled")[0]
        inside = _inside_nodes(nodes, root.bounds)
        combined = " ".join(n.text for n in inside if n.text)
        assert combined.lower().count("approved") == 1, (
            f"S15-T2: accepted decision label not shown exactly once in "
            f"settled card: {combined!r}"
        )
    finally:
        gw.stop()


def test_S15_T2_approve_posts_decision_settles_card_gating_contract(
    gateway_factory,
) -> None:
    turns = [
        turn(
            "open_p1",
            [
                surface_commit("s1", approval_surface("s1", prompt_id="p1"), 1),
                turn_complete(),
            ],
            "turn-p1",
            message_id="msg-p1",
        ),
        turn(
            "open_p2",
            [
                surface_commit("s2", approval_surface("s2", prompt_id="p2"), 1),
                turn_complete(),
            ],
            "turn-p2",
            message_id="msg-p2",
        ),
    ]
    prompts = {
        "p1": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-1"],
        },
        "p2": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-2"],
        },
    }
    gw = gateway_factory(_approval_fixture(turns=turns, prompts=prompts))
    try:
        resp = gw.post_message(
            "conv-1", "open_p1", client_msg_id="cm-p1", idempotency_key="cm-p1"
        )
        assert resp.status_code == 202, resp.text
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "open",
            timeout=10.0,
            description="p1 open",
        )
        assert snap["pendingCount"] == 1, snap
        assert not _protected_actions(gw), (
            f"S15-T2 gating: gated action ran before any response: {gw.effects()!r}"
        )

        def post(pid, key, rev, answer):
            body = {
                "clientMsgId": key,
                "promptRevision": rev,
                "answer": answer,
            }
            return gw.post_prompt_response("conv-1", pid, body, idem_key=key)

        r_dec = post(
            "p1",
            "bad-dec",
            1,
            {"kind": "decision", "decision": "approve", "otherText": "x"},
        )
        assert r_dec.status_code in (400, 422), r_dec.text
        assert (r_dec.json().get("detail") or {}).get("code") == "invalid_answer"
        r_choice = post(
            "p1",
            "bad-choice",
            1,
            {"kind": "choice", "optionIds": ["a"], "otherText": "x"},
        )
        assert r_choice.status_code in (400, 422), r_choice.text
        assert (
            (r_choice.json().get("detail") or {}).get("code") == "invalid_answer"
        )
        time.sleep(0.2)
        assert not _prompt_responses(gw, "p1")
        snap = gw.snapshot("conv-1").json()
        assert (_prompt_state(snap, "p1") or {}).get("status") == "open", snap
        assert snap["pendingCount"] == 1, snap

        r_stale = post(
            "p1", "stale-p1", 99, {"kind": "decision", "decision": "approve"}
        )
        assert r_stale.status_code == 409, r_stale.text
        assert r_stale.json()["detail"]["code"] == "stale_revision", r_stale.text
        r_unrel = post(
            "nope", "unrel", 1, {"kind": "decision", "decision": "approve"}
        )
        assert r_unrel.status_code == 404, r_unrel.text
        assert not _protected_actions(gw), (
            f"S15-T2 gating: rejected answer ran gated action: {gw.effects()!r}"
        )

        r_p2_msg = gw.post_message(
            "conv-1",
            "open_p2",
            client_msg_id="cm-p2",
            idempotency_key="cm-p2",
        )
        assert r_p2_msg.status_code == 202, r_p2_msg.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p2") or {}).get("status") == "open",
            timeout=10.0,
            description="p2 open",
        )
        r_deny = post(
            "p2", "deny-p2", 1, {"kind": "decision", "decision": "deny"}
        )
        assert r_deny.status_code == 200, r_deny.text
        assert r_deny.json().get("status") == "settled", r_deny.text
        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p2")) == 1,
            timeout=10.0,
            description="prompt_response p2",
        )
        assert len(_prompt_responses(gw, "p2")) == 1
        assert not _protected_actions(gw, "protected-action-2"), gw.effects()
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p2") or {}).get("status") == "settled",
            timeout=10.0,
            description="p2 settled",
        )
        assert snap["pendingCount"] == 1, snap

        approve_body = {
            "clientMsgId": "approve-p1",
            "promptRevision": 1,
            "answer": {"kind": "decision", "decision": "approve"},
        }
        r_ok = gw.post_prompt_response(
            "conv-1", "p1", approve_body, idem_key="approve-p1"
        )
        assert r_ok.status_code == 200, r_ok.text
        j_ok = r_ok.json()
        assert j_ok.get("status") == "settled", j_ok
        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p1")) == 1
            and len(_protected_actions(gw, "protected-action-1")) == 1,
            timeout=10.0,
            description="prompt_response p1 and protected action",
        )
        assert len(_prompt_responses(gw, "p1")) == 1
        assert len(_protected_actions(gw, "protected-action-1")) == 1
        r_replay = gw.post_prompt_response(
            "conv-1", "p1", approve_body, idem_key="approve-p1"
        )
        assert r_replay.status_code == 200, r_replay.text
        assert r_replay.json() == j_ok, (
            f"S15-T2 gating: replay changed body: {r_replay.json()} vs {j_ok}"
        )
        time.sleep(0.3)
        assert len(_prompt_responses(gw, "p1")) == 1, gw.effects()
        assert len(_protected_actions(gw, "protected-action-1")) == 1, (
            gw.effects()
        )
    finally:
        gw.stop()


def test_S15_T2_approve_posts_decision_settles_card_concurrency_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "open_p9",
                    [
                        surface_commit(
                            "s9", approval_surface("s9", prompt_id="p9"), 1
                        ),
                        turn_complete(),
                    ],
                    "turn-p9",
                    message_id="msg-p9",
                )
            ],
            prompts={
                "p9": {
                    "kind": "approval",
                    "revision": 1,
                    "gatedActions": ["protected-action-9"],
                }
            },
        )
    )
    try:
        resp = gw.post_message(
            "conv-1", "open_p9", client_msg_id="cm-p9", idempotency_key="cm-p9"
        )
        assert resp.status_code == 202, resp.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p9") or {}).get("status") == "open",
            timeout=10.0,
            description="p9 open",
        )

        def fire(i):
            body = {
                "clientMsgId": f"conc-{i}",
                "promptRevision": 1,
                "answer": {"kind": "decision", "decision": "approve"},
            }
            return gw.post_prompt_response(
                "conv-1", "p9", body, idem_key=f"conc-{i}"
            )

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(fire, range(5)))
        statuses = [r.status_code for r in results]
        assert statuses.count(200) == 1, (
            f"S15-T2 concurrency: expected exactly one 200, got {statuses}: "
            f"{[r.text for r in results]}"
        )
        assert statuses.count(409) == 4, (
            f"S15-T2 concurrency: expected four 409, got {statuses}"
        )

        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p9")) == 1
            and len(_protected_actions(gw, "protected-action-9")) == 1,
            timeout=10.0,
            description="single prompt_response and protected action",
        )
        time.sleep(0.2)
        assert len(_prompt_responses(gw, "p9")) == 1, gw.effects()
        assert len(_protected_actions(gw, "protected-action-9")) == 1, (
            gw.effects()
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p9") or {}).get("status") == "settled"
            and s.get("pendingCount") == 0,
            timeout=10.0,
            description="p9 settled once",
        )
        p9_states = [
            p for p in snap.get("promptStates", [])
            if p.get("promptId") == "p9"
        ]
        assert len(p9_states) == 1, p9_states
        assert p9_states[0]["status"] == "settled"
        assert snap["pendingCount"] == 0, snap
    finally:
        gw.stop()


def test_S15_T3_pending_survives_kill_and_relaunch(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_approval_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("open_approval")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_pending_count_conv-1"))
            and find_desc(ns, "horizon_pending_count_conv-1")[0].text.strip()
            == "1",
            timeout=10.0,
            description="pending count UI = 1",
        )
        app.relaunch_unlocked()
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 open")
            and bool(find_desc(ns, "horizon_approval_s1_approve"))
            and bool(find_desc(ns, "horizon_approval_s1_deny")),
            timeout=15.0,
            description="approval card restored after relaunch",
        )
        surface_nodes = find_desc(nodes, "horizon_surface_s1")
        assert len(surface_nodes) == 1, (
            f"S15-T3: duplicate approval card nodes after relaunch: {surface_nodes!r}"
        )
        approve = find_desc(nodes, "horizon_approval_s1_approve")
        deny = find_desc(nodes, "horizon_approval_s1_deny")
        assert approve and approve[0].clickable is True, approve
        assert deny and deny[0].clickable is True, deny
        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_pending_count_conv-1"))
            and find_desc(ns, "horizon_pending_count_conv-1")[0].text.strip()
            == "1",
            timeout=10.0,
            description="pending count still 1 after relaunch",
        )
        assert find_desc(nodes, "horizon_pending_count_conv-1")[0].text.strip() == "1"

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: s.get("pendingCount") == 1
            and (_prompt_state(s, "p1") or {}).get("status") == "open"
            and (_surface_entry(s, "s1") or {}).get("status") == "open",
            timeout=10.0,
            description="snapshot p1 + s1 open after relaunch",
        )
        assert snap["pendingCount"] == 1, snap
        assert (_prompt_state(snap, "p1") or {}).get("status") == "open"
        s1_entries = [
            e for e in snap.get("entries", [])
            if e.get("kind") == "surface" and e.get("id") == "s1"
        ]
        assert len(s1_entries) == 1, (
            f"S15-T3: surface s1 duplicated in snapshot entries: {s1_entries!r}"
        )
    finally:
        gw.stop()


def test_S15_T3_pending_survives_kill_and_relaunch_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(_approval_fixture())
    try:
        resp = gw.post_message(
            "conv-1",
            "open_approval",
            client_msg_id="cm-persist",
            idempotency_key="cm-persist",
        )
        assert resp.status_code == 202, resp.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "open"
            and (_surface_entry(s, "s1") or {}).get("status") == "open",
            timeout=10.0,
            description="p1 + s1 open before restart",
        )
        gw.restart()
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 1, snap
        assert (_prompt_state(snap, "p1") or {}).get("status") == "open", snap
        assert (_surface_entry(snap, "s1") or {}).get("status") == "open", snap
        s1_entries = [
            e for e in snap.get("entries", [])
            if e.get("kind") == "surface" and e.get("id") == "s1"
        ]
        assert len(s1_entries) == 1, (
            f"S15-T3 contract: surface s1 duplicated: {s1_entries!r}"
        )
        p1_states = [
            p for p in snap.get("promptStates", [])
            if p.get("promptId") == "p1"
        ]
        assert len(p1_states) == 1, p1_states
        started = [
            e for e in gw.effects() if e.get("effect") == "turn_started"
        ]
        assert len(started) == 1, (
            f"S15-T3 contract: turn re-executed after restart: {started!r}"
        )
    finally:
        gw.stop()


def test_S15_T4_clarification_other_posts_and_clears_pending(
    app, gateway_factory
) -> None:
    clarify = clarification_surface(
        "s1",
        [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
        prompt_id="p3",
        title="Which room?",
    )
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "open_clarify",
                    [surface_commit("s1", clarify, 1), turn_complete()],
                    "turn-clarify",
                    message_id="msg-clarify",
                )
            ],
            prompts={"p3": {"kind": "clarification", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("open_clarify")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_pending_count_conv-1"))
            and find_desc(ns, "horizon_pending_count_conv-1")[0].text.strip()
            == "1",
            timeout=10.0,
            description="pending count UI = 1",
        )
        app.tap_desc("horizon_clarify_s1_option_other")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_clarify_s1_other_field"))
            and find_desc(ns, "horizon_clarify_s1_other_field")[0].enabled
            and "edit" in find_desc(
                ns, "horizon_clarify_s1_other_field"
            )[0].cls.lower(),
            timeout=10.0,
            description="clarify Other field editable",
        )
        app.type_into("horizon_clarify_s1_other_field", "custom_clarify")
        app.tap_desc("horizon_clarify_s1_send")
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)

        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p3")) == 1,
            timeout=10.0,
            description="prompt_response p3",
        )
        responses = _prompt_responses(gw, "p3")
        assert len(responses) == 1, responses
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "choice", answer
        assert (answer.get("optionIds") or []) == [], answer
        assert answer.get("otherText") == "custom_clarify", answer

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p3") or {}).get("status") == "settled"
            and s.get("pendingCount") == 0,
            timeout=10.0,
            description="p3 settled and pendingCount 0",
        )
        assert (_prompt_state(snap, "p3") or {}).get("status") == "settled"
        assert snap["pendingCount"] == 0, snap

        def settled(ns):
            return (
                has_desc(ns, "horizon_surface_s1 settled")
                and "custom_clarify" in texts_joined(ns)
                and not has_desc(ns, "horizon_clarify_s1_option_")
                and not has_desc(ns, "horizon_clarify_s1_send")
            )

        nodes = app.wait_nodes(
            settled, timeout=10.0, description="settled clarification card"
        )
        root = find_desc(nodes, "horizon_surface_s1 settled")[0]
        inside = _inside_nodes(nodes, root.bounds)
        assert "custom_clarify" in texts_joined(inside), (
            f"S15-T4: custom answer missing from settled card: "
            f"{texts_joined(inside)!r}"
        )
        assert not has_desc(nodes, "horizon_clarify_s1_option_")
        assert not has_desc(nodes, "horizon_clarify_s1_send")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_pending_count_conv-1"))
            and find_desc(ns, "horizon_pending_count_conv-1")[0].text.strip()
            == "0",
            timeout=10.0,
            description="pending count UI = 0",
        )
    finally:
        gw.stop()


def test_S15_T4_clarification_other_posts_and_clears_pending_contract(
    gateway_factory,
) -> None:
    turns = [
        turn(
            "clar_c1",
            [
                surface_commit(
                    "s1",
                    clarification_surface(
                        "s1",
                        [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
                        prompt_id="p1",
                    ),
                    1,
                ),
                turn_complete(),
            ],
            "turn-c1",
            message_id="msg-c1",
        ),
        turn(
            "clar_c2",
            [
                surface_commit(
                    "s2",
                    clarification_surface(
                        "s2",
                        [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
                        prompt_id="p2",
                    ),
                    1,
                ),
                turn_complete(),
            ],
            "turn-c2",
            message_id="msg-c2",
        ),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=turns,
            prompts={
                "p1": {"kind": "clarification", "revision": 1},
                "p2": {"kind": "clarification", "revision": 1},
            },
        )
    )
    try:
        for trigger, key in (("clar_c1", "cm-c1"), ("clar_c2", "cm-c2")):
            resp = gw.post_message(
                "conv-1",
                trigger,
                client_msg_id=key,
                idempotency_key=key,
            )
            assert resp.status_code == 202, resp.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "open"
            and (_prompt_state(s, "p2") or {}).get("status") == "open",
            timeout=10.0,
            description="p1 and p2 open",
        )

        def post(pid, key, answer):
            body = {
                "clientMsgId": key,
                "promptRevision": 1,
                "answer": answer,
            }
            return gw.post_prompt_response("conv-1", pid, body, idem_key=key)

        r_bad = post(
            "p1",
            "both-1",
            {"kind": "choice", "optionIds": ["yes"], "otherText": "x"},
        )
        assert r_bad.status_code in (400, 422), r_bad.text
        assert (
            (r_bad.json().get("detail") or {}).get("code") == "invalid_answer"
        )
        time.sleep(0.2)
        assert not _prompt_responses(gw, "p1")
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 2, snap
        assert (_prompt_state(snap, "p1") or {}).get("status") == "open"

        r_p1 = post(
            "p1",
            "pick-1",
            {"kind": "choice", "optionIds": ["yes"], "otherText": None},
        )
        assert r_p1.status_code == 200, r_p1.text
        canon1 = (r_p1.json().get("settlement") or {}).get("answer") or {}
        assert canon1.get("optionIds") == ["yes"], canon1
        assert not canon1.get("otherText"), canon1
        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p1")) == 1,
            timeout=10.0,
            description="prompt_response p1",
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: s.get("pendingCount") == 1
            and (_prompt_state(s, "p1") or {}).get("status") == "settled",
            timeout=10.0,
            description="p1 settled, pendingCount 1",
        )
        assert snap["pendingCount"] == 1, snap

        r_p2 = post(
            "p2",
            "free-2",
            {"kind": "choice", "optionIds": [], "otherText": "free text"},
        )
        assert r_p2.status_code == 200, r_p2.text
        canon2 = (r_p2.json().get("settlement") or {}).get("answer") or {}
        assert (canon2.get("optionIds") or []) == [], canon2
        assert canon2.get("otherText") == "free text", canon2
        _wait_effects(
            gw,
            lambda effs: len(_prompt_responses(gw, "p2")) == 1,
            timeout=10.0,
            description="prompt_response p2",
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: s.get("pendingCount") == 0
            and (_prompt_state(s, "p2") or {}).get("status") == "settled",
            timeout=10.0,
            description="p2 settled, pendingCount 0",
        )
        assert snap["pendingCount"] == 0, snap
        time.sleep(0.2)
        assert len(_prompt_responses(gw, "p1")) == 1, gw.effects()
        assert len(_prompt_responses(gw, "p2")) == 1, gw.effects()
    finally:
        gw.stop()


def test_S15_T5_approval_auto_denies_after_expiry(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        _approval_fixture(),
        env_overrides={"HORIZON_APPROVAL_TTL_SECONDS": "2"},
    )
    try:
        resp = gw.post_message(
            "conv-1",
            "open_approval",
            client_msg_id="cm-exp",
            idempotency_key="cm-exp",
        )
        assert resp.status_code == 202, resp.text
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "open",
            timeout=10.0,
            description="p1 open before expiry",
        )
        assert snap["pendingCount"] == 1, snap
        assert (_prompt_state(snap, "p1") or {}).get("status") == "open"

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (_prompt_state(s, "p1") or {}).get("status") == "expired"
            and s.get("pendingCount") == 0
            and (_surface_entry(s, "s1") or {}).get("status") == "expired",
            timeout=10.0,
            description="p1/s1 expired after TTL",
        )
        p1 = _prompt_state(snap, "p1")
        assert p1 is not None and p1.get("status") == "expired", p1
        s1 = _surface_entry(snap, "s1")
        assert s1 is not None and s1.get("status") == "expired", s1
        assert snap["pendingCount"] == 0, snap
        assert not _protected_actions(gw), (
            f"S15-T5: auto-deny ran gated action: {gw.effects()!r}"
        )

        late_body = {
            "clientMsgId": "late-approve",
            "promptRevision": 1,
            "answer": {"kind": "decision", "decision": "approve"},
        }
        r_late = gw.post_prompt_response(
            "conv-1", "p1", late_body, idem_key="late-approve"
        )
        assert r_late.status_code in (409, 410), r_late.text
        time.sleep(0.2)
        assert not _protected_actions(gw), (
            f"S15-T5: late approve ran gated action: {gw.effects()!r}"
        )
    finally:
        gw.stop()
