"""S13 — choice cards (multi/single select) including trailing Other."""

from __future__ import annotations

import time

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    fixture,
    multi_select_surface,
    single_select_surface,
    surface_commit,
    turn,
    turn_complete,
)
from helpers.b003_ui import find_desc, has_desc, texts_joined

OPTIONS_ABC = [
    {"id": "a", "label": "A"},
    {"id": "b", "label": "B"},
    {"id": "c", "label": "C"},
]
OPTIONS_XY = [{"id": "x", "label": "X"}, {"id": "y", "label": "Y"}]


def _multi_surface(sid="s1", prompt_id="p1"):
    return multi_select_surface(sid, OPTIONS_ABC, prompt_id=prompt_id)


def _single_surface(sid="s2", prompt_id="p2"):
    return single_select_surface(sid, OPTIONS_XY, prompt_id=prompt_id)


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


def _prompt_responses(gateway, pid):
    return [
        e for e in gateway.effects()
        if e.get("effect") == "prompt_response" and e.get("promptId") == pid
    ]


def _prompt_posts(gateway, pid):
    needle = f"/prompts/{pid}/responses"
    return [
        r for r in gateway.requests()
        if r.get("method", "").upper() == "POST"
        and needle in (r.get("path") or "")
    ]


def _inside_text(nodes, root_desc):
    roots = find_desc(nodes, root_desc)
    if not roots:
        return texts_joined(nodes), []
    x1, y1, x2, y2 = roots[0].bounds
    inside = [
        n for n in nodes
        if x1 <= n.center[0] <= x2 and y1 <= n.center[1] <= y2
    ]
    text = texts_joined(inside) or texts_joined(nodes)
    return text, inside


def _choice_fixture():
    events = [
        surface_commit("s1", _multi_surface(), 1),
        surface_commit("s2", _single_surface(), 1),
        turn_complete(),
    ]
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn("choices", events, "turn-choices", message_id="msg-choices")
        ],
        prompts={
            "p1": {"kind": "multi_select", "revision": 1},
            "p2": {"kind": "single_select", "revision": 1},
        },
    )


def test_S13_T1_choice_card_trailing_other_with_free_text(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_choice_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("choices")
        app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 open")
            and has_desc(ns, "horizon_surface_s2 open"),
            timeout=15.0,
            description="both choice cards open",
        )
        for sid, ids in (("s1", ["a", "b", "c"]), ("s2", ["x", "y"])):
            nodes = app.dump_nodes()
            named = []
            for oid in ids:
                found = find_desc(nodes, f"horizon_choice_{sid}_option_{oid}")
                assert found, f"S13-T1: missing option {sid}/{oid}"
                named.append(found[0])
            other = find_desc(nodes, f"horizon_choice_{sid}_option_other")
            assert other, f"S13-T1: trailing Other missing on {sid}"
            for named_node in named:
                assert other[0].bounds[1] > named_node.bounds[1], (
                    f"S13-T1: Other is not layout-last on {sid}: "
                    f"other={other[0].bounds}, named={named_node.bounds}"
                )

        app.tap_desc("horizon_choice_s1_option_other")
        field1 = app.node_desc("horizon_choice_s1_other_field", timeout=10.0)
        assert field1.enabled is True
        assert "edit" in field1.cls.lower(), (
            f"S13-T1: s1 other field is not editable: {field1!r}"
        )
        app.tap_desc("horizon_choice_s2_option_other")
        field2 = app.node_desc("horizon_choice_s2_other_field", timeout=10.0)
        assert field2.enabled is True
        assert "edit" in field2.cls.lower(), (
            f"S13-T1: s2 other field is not editable: {field2!r}"
        )
    finally:
        gw.stop()


def test_S13_T2_multi_select_ticks_no_network_until_send(
    app, gateway_factory
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "multi_ticks",
                    [surface_commit("s1", _multi_surface(), 1), turn_complete()],
                    "turn-mticks",
                    message_id="msg-mticks",
                )
            ],
            prompts={"p1": {"kind": "multi_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("multi_ticks")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        for oid in ("a", "b", "c"):
            app.tap_desc(f"horizon_choice_s1_option_{oid}")
            time.sleep(0.15)
        nodes = app.wait_nodes(
            lambda ns: all(
                bool(find_desc(ns, f"horizon_choice_s1_option_{oid}"))
                and find_desc(ns, f"horizon_choice_s1_option_{oid}")[0].selected
                for oid in ("a", "b", "c")
            ),
            timeout=10.0,
            description="all three multi-select options selected",
        )
        for oid in ("a", "b", "c"):
            node = find_desc(nodes, f"horizon_choice_s1_option_{oid}")[0]
            assert node.selected is True, f"S13-T2: option {oid} not selected"
        time.sleep(1.0)
        assert not _prompt_responses(gw, "p1"), (
            "S13-T2: tick selection sent prompt_response before Send"
        )
        assert not _prompt_posts(gw, "p1"), (
            "S13-T2: tick selection POSTed response before Send"
        )
        assert has_desc(app.dump_nodes(), "horizon_surface_s1 open")
    finally:
        gw.stop()


def _multi_only_fixture(trigger="multi_ticks"):
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                trigger,
                [surface_commit("s1", _multi_surface(), 1), turn_complete()],
                f"turn-{trigger}",
                message_id=f"msg-{trigger}",
            )
        ],
        prompts={"p1": {"kind": "multi_select", "revision": 1}},
    )


def test_S13_T3_multi_select_single_request_settled(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_multi_only_fixture("multi_ticks"))
    try:
        app.boot_paired(gw)
        app.send_composer("multi_ticks")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        for oid in ("a", "b", "c"):
            app.tap_desc(f"horizon_choice_s1_option_{oid}")
            time.sleep(0.15)
        app.wait_nodes(
            lambda ns: all(
                bool(find_desc(ns, f"horizon_choice_s1_option_{oid}"))
                and find_desc(ns, f"horizon_choice_s1_option_{oid}")[0].selected
                for oid in ("a", "b", "c")
            ),
            timeout=10.0,
            description="options a,b,c selected",
        )
        app.tap_desc("horizon_choice_s1_send")
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        responses = _prompt_responses(gw, "p1")
        assert len(responses) == 1, f"S13-T3: expected 1 response, got {responses!r}"
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "choice", answer
        assert sorted(answer.get("optionIds") or []) == ["a", "b", "c"], answer
        assert not answer.get("otherText"), answer

        def settled(ns):
            if not has_desc(ns, "horizon_surface_s1 settled"):
                return False
            if has_desc(ns, "horizon_choice_s1_option_") or has_desc(
                ns, "horizon_choice_s1_send"
            ):
                return False
            text, _inside = _inside_text(ns, "horizon_surface_s1 settled")
            return all(lbl in text for lbl in ("A", "B", "C"))

        nodes = app.wait_nodes(
            settled, timeout=10.0, description="settled multi-select read-only"
        )
        text, inside = _inside_text(nodes, "horizon_surface_s1 settled")
        for label in ("A", "B", "C"):
            assert label in text, f"S13-T3: settled card missing label {label}"
        controls = [
            n for n in inside
            if "horizon_choice_s1_option_" in n.desc
            or "horizon_choice_s1_send" in n.desc
        ]
        assert not controls, f"S13-T3: controls remained in settled card: {controls}"
        assert not has_desc(nodes, "horizon_choice_s1_option_")
        assert not has_desc(nodes, "horizon_choice_s1_send")
    finally:
        gw.stop()


def _open_prompt_via_http(gateway, trigger, sid, pid):
    resp = gateway.post_message(
        "conv-1",
        trigger,
        client_msg_id=f"cm-{trigger}",
        idempotency_key=f"cm-{trigger}",
    )
    assert resp.status_code == 202, resp.text
    return _wait_snapshot(
        gateway,
        "conv-1",
        lambda s: any(
            e.get("kind") == "surface" and e.get("id") == sid
            for e in s.get("entries", [])
        )
        and any(
            p.get("promptId") == pid and p.get("status") == "open"
            for p in s.get("promptStates", [])
        ),
        timeout=10.0,
        description=f"surface {sid} / prompt {pid} open",
    )


def test_S13_T3_multi_select_single_request_settled_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "multic",
                    [surface_commit("s1", _multi_surface(), 1), turn_complete()],
                    "turn-multic",
                    message_id="msg-multic",
                )
            ],
            prompts={"p1": {"kind": "multi_select", "revision": 1}},
        )
    )
    try:
        _open_prompt_via_http(gw, "multic", "s1", "p1")

        invalid = {
            "clientMsgId": "inv-m",
            "promptRevision": 1,
            "answer": {
                "kind": "choice",
                "optionIds": ["a", "zzz"],
                "otherText": None,
            },
        }
        r_inv = gw.post_prompt_response("conv-1", "p1", invalid, idem_key="inv-m")
        assert r_inv.status_code in (400, 422), r_inv.text
        detail = r_inv.json().get("detail") or {}
        assert detail.get("code") == "invalid_answer", r_inv.text
        ferr = detail.get("fieldErrors") or {}
        assert any(
            "zzz" in str(k) or "zzz" in str(v) for k, v in ferr.items()
        ), f"S13-T3 contract: bad option not named in fieldErrors: {detail}"
        time.sleep(0.3)
        assert not _prompt_responses(gw, "p1")
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 1, snap

        stale = {
            "clientMsgId": "stale-m",
            "promptRevision": 99,
            "answer": {
                "kind": "choice",
                "optionIds": ["a", "b", "c"],
                "otherText": None,
            },
        }
        r_stale = gw.post_prompt_response(
            "conv-1", "p1", stale, idem_key="stale-m"
        )
        assert r_stale.status_code == 409, r_stale.text
        assert r_stale.json()["detail"]["code"] == "stale_revision", r_stale.text

        body = {
            "clientMsgId": "ok-m",
            "promptRevision": 1,
            "answer": {
                "kind": "choice",
                "optionIds": ["a", "b", "c"],
                "otherText": None,
            },
        }
        r1 = gw.post_prompt_response("conv-1", "p1", body, idem_key="ok-m")
        assert r1.status_code == 200, r1.text
        j1 = r1.json()
        assert j1.get("status") == "settled", j1
        canonical = (j1.get("settlement") or {}).get("answer") or {}
        assert canonical.get("kind") == "choice"
        assert sorted(canonical.get("optionIds") or []) == ["a", "b", "c"]
        assert not canonical.get("otherText"), canonical

        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        r2 = gw.post_prompt_response("conv-1", "p1", body, idem_key="ok-m")
        assert r2.status_code == 200, r2.text
        assert r2.json() == j1, (
            f"S13-T3 contract: idempotent replay changed body: {r2.json()} vs {j1}"
        )
        time.sleep(0.3)
        assert len(_prompt_responses(gw, "p1")) == 1, gw.effects()

        conflict = {
            "clientMsgId": "ok-m",
            "promptRevision": 1,
            "answer": {
                "kind": "choice",
                "optionIds": ["a"],
                "otherText": None,
            },
        }
        r3 = gw.post_prompt_response(
            "conv-1", "p1", conflict, idem_key="ok-m"
        )
        assert r3.status_code == 409, r3.text
        assert r3.json()["detail"]["code"] == "idempotency_conflict", r3.text
    finally:
        gw.stop()


def test_S13_T4_other_custom_answer_submits_settled(
    app, gateway_factory
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "multi_other",
                    [surface_commit("s1", _multi_surface(), 1), turn_complete()],
                    "turn-mother",
                    message_id="msg-mother",
                ),
                turn(
                    "single_other",
                    [
                        surface_commit(
                            "s2", _single_surface(prompt_id="p2"), 1
                        ),
                        turn_complete(),
                    ],
                    "turn-sother",
                    message_id="msg-sother",
                ),
            ],
            prompts={
                "p1": {"kind": "multi_select", "revision": 1},
                "p2": {"kind": "single_select", "revision": 1},
            },
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("multi_other")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.tap_desc("horizon_choice_s1_option_a")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_a"))
            and find_desc(ns, "horizon_choice_s1_option_a")[0].selected,
            timeout=10.0,
            description="multi option a selected",
        )
        app.tap_desc("horizon_choice_s1_option_other")
        app.node_desc("horizon_choice_s1_other_field", timeout=10.0)
        app.type_into("horizon_choice_s1_other_field", "custom_note")
        app.tap_desc("horizon_choice_s1_send")
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        responses = _prompt_responses(gw, "p1")
        assert len(responses) == 1, responses
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "choice", answer
        assert answer.get("optionIds") == ["a"], answer
        assert answer.get("otherText") == "custom_note", answer

        def multi_settled(ns):
            if not has_desc(ns, "horizon_surface_s1 settled"):
                return False
            if has_desc(ns, "horizon_choice_s1_option_") or has_desc(
                ns, "horizon_choice_s1_send"
            ):
                return False
            text, _inside = _inside_text(ns, "horizon_surface_s1 settled")
            return "custom_note" in text

        nodes = app.wait_nodes(
            multi_settled, timeout=10.0, description="settled multi+other card"
        )
        text, _inside = _inside_text(nodes, "horizon_surface_s1 settled")
        assert "custom_note" in text
        assert "A" in text
        assert not has_desc(nodes, "horizon_choice_s1_option_")
        assert not has_desc(nodes, "horizon_choice_s1_send")

        app.send_composer("single_other")
        app.wait_desc("horizon_surface_s2 open", timeout=15.0)
        app.tap_desc("horizon_choice_s2_option_x")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s2_option_x"))
            and find_desc(ns, "horizon_choice_s2_option_x")[0].selected,
            timeout=10.0,
            description="single option x selected",
        )
        app.tap_desc("horizon_choice_s2_option_other")
        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s2_option_x"))
            and not find_desc(ns, "horizon_choice_s2_option_x")[0].selected
            and has_desc(ns, "horizon_choice_s2_other_field"),
            timeout=10.0,
            description="single Other replaces named pick",
        )
        assert not find_desc(nodes, "horizon_choice_s2_option_x")[0].selected
        app.type_into("horizon_choice_s2_other_field", "only_custom")
        app.tap_desc("horizon_choice_s2_send")
        app.wait_desc("horizon_surface_s2 settled", timeout=15.0)
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response"
                and e.get("promptId") == "p2"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p2",
        )
        responses2 = _prompt_responses(gw, "p2")
        assert len(responses2) == 1, responses2
        answer2 = responses2[0].get("answer") or {}
        assert answer2.get("kind") == "choice", answer2
        assert (answer2.get("optionIds") or []) == [], answer2
        assert answer2.get("otherText") == "only_custom", answer2

        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s2 settled")
            and not has_desc(ns, "horizon_choice_s2_option_")
            and not has_desc(ns, "horizon_choice_s2_send"),
            timeout=15.0,
            description="settled single+other card",
        )
        text2, inside2 = _inside_text(nodes, "horizon_surface_s2 settled")
        assert "only_custom" in text2
        node_texts = [n.text.strip() for n in inside2 if n.text.strip()]
        assert "X" not in node_texts, (
            f"S13-T4: replaced label X still shown as accepted value: {node_texts}"
        )
    finally:
        gw.stop()


def test_S13_T5_single_select_send_settled_and_other_replaces(
    app, gateway_factory
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "single_pick",
                    [
                        surface_commit(
                            "s1",
                            single_select_surface(
                                "s1", OPTIONS_XY, prompt_id="p1"
                            ),
                            1,
                        ),
                        turn_complete(),
                    ],
                    "turn-spick",
                    message_id="msg-spick",
                )
            ],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("single_pick")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.tap_desc("horizon_choice_s1_option_x")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_x"))
            and find_desc(ns, "horizon_choice_s1_option_x")[0].selected,
            timeout=10.0,
            description="single option x selected",
        )
        app.tap_desc("horizon_choice_s1_send")
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        responses = _prompt_responses(gw, "p1")
        assert len(responses) == 1, responses
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "choice", answer
        assert answer.get("optionIds") == ["x"], answer
        assert not answer.get("otherText"), answer

        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 settled")
            and not has_desc(ns, "horizon_choice_s1_option_")
            and not has_desc(ns, "horizon_choice_s1_send"),
            timeout=10.0,
            description="settled single-select read-only",
        )
        text, _inside = _inside_text(nodes, "horizon_surface_s1 settled")
        assert "X" in text
        assert not has_desc(nodes, "horizon_choice_s1_option_")
        assert not has_desc(nodes, "horizon_choice_s1_send")
    finally:
        gw.stop()


def test_S13_T5_single_select_send_settled_and_other_replaces_contract(
    gateway_factory,
) -> None:
    turns = [
        turn(
            "single_valid",
            [
                surface_commit(
                    "s1", single_select_surface("s1", OPTIONS_XY, prompt_id="p1"), 1
                ),
                turn_complete(),
            ],
            "turn-p1",
            message_id="msg-p1",
        ),
        turn(
            "single_both",
            [
                surface_commit(
                    "s2", single_select_surface("s2", OPTIONS_XY, prompt_id="p2"), 1
                ),
                turn_complete(),
            ],
            "turn-p2",
            message_id="msg-p2",
        ),
        turn(
            "single_other",
            [
                surface_commit(
                    "s3", single_select_surface("s3", OPTIONS_XY, prompt_id="p3"), 1
                ),
                turn_complete(),
            ],
            "turn-p3",
            message_id="msg-p3",
        ),
        turn(
            "single_multi",
            [
                surface_commit(
                    "s4", single_select_surface("s4", OPTIONS_XY, prompt_id="p4"), 1
                ),
                turn_complete(),
            ],
            "turn-p4",
            message_id="msg-p4",
        ),
        turn(
            "multi_accompany",
            [
                surface_commit(
                    "s5", multi_select_surface("s5", OPTIONS_ABC, prompt_id="p5"), 1
                ),
                turn_complete(),
            ],
            "turn-p5",
            message_id="msg-p5",
        ),
    ]
    prompts = {
        "p1": {"kind": "single_select", "revision": 1},
        "p2": {"kind": "single_select", "revision": 1},
        "p3": {"kind": "single_select", "revision": 1},
        "p4": {"kind": "single_select", "revision": 1},
        "p5": {"kind": "multi_select", "revision": 1},
    }
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=turns,
            prompts=prompts,
        )
    )
    try:
        _open_prompt_via_http(gw, "single_valid", "s1", "p1")
        _open_prompt_via_http(gw, "single_both", "s2", "p2")
        _open_prompt_via_http(gw, "single_other", "s3", "p3")
        _open_prompt_via_http(gw, "single_multi", "s4", "p4")
        _open_prompt_via_http(gw, "multi_accompany", "s5", "p5")

        def post(pid, key, answer):
            body = {
                "clientMsgId": key,
                "promptRevision": 1,
                "answer": answer,
            }
            return gw.post_prompt_response("conv-1", pid, body, idem_key=key)

        r_both = post(
            "p2",
            "both-1",
            {"kind": "choice", "optionIds": ["x"], "otherText": "foo"},
        )
        assert r_both.status_code in (400, 422), r_both.text
        assert (r_both.json().get("detail") or {}).get("code") == "invalid_answer"
        r_multi = post(
            "p4",
            "multi-1",
            {"kind": "choice", "optionIds": ["x", "y"], "otherText": None},
        )
        assert r_multi.status_code in (400, 422), r_multi.text
        assert (r_multi.json().get("detail") or {}).get("code") == "invalid_answer"
        time.sleep(0.3)
        assert not _prompt_responses(gw, "p2")
        assert not _prompt_responses(gw, "p4")

        snap = gw.snapshot("conv-1").json()
        status_by_prompt = {
            p.get("promptId"): p.get("status")
            for p in snap.get("promptStates", [])
        }
        assert status_by_prompt.get("p2") == "open", snap
        assert status_by_prompt.get("p4") == "open", snap

        r_pick = post(
            "p1", "pick-1", {"kind": "choice", "optionIds": ["x"], "otherText": None}
        )
        assert r_pick.status_code == 200, r_pick.text
        canon_pick = (r_pick.json().get("settlement") or {}).get("answer") or {}
        assert canon_pick.get("optionIds") == ["x"], canon_pick
        assert not canon_pick.get("otherText"), canon_pick

        r_other = post(
            "p3",
            "other-1",
            {"kind": "choice", "optionIds": [], "otherText": "custom"},
        )
        assert r_other.status_code == 200, r_other.text
        canon_other = (r_other.json().get("settlement") or {}).get("answer") or {}
        assert (canon_other.get("optionIds") or []) == [], canon_other
        assert canon_other.get("otherText") == "custom", canon_other

        r_acc = post(
            "p5",
            "accompany-1",
            {"kind": "choice", "optionIds": ["a"], "otherText": "extra"},
        )
        assert r_acc.status_code == 200, r_acc.text
        canon_acc = (r_acc.json().get("settlement") or {}).get("answer") or {}
        assert canon_acc.get("optionIds") == ["a"], canon_acc
        assert canon_acc.get("otherText") == "extra", canon_acc

        _wait_effects(
            gw,
            lambda effs: all(
                any(
                    e.get("effect") == "prompt_response"
                    and e.get("promptId") == pid
                    for e in effs
                )
                for pid in ("p1", "p3", "p5")
            ),
            timeout=10.0,
            description="prompt_response for p1/p3/p5",
        )
        for pid in ("p1", "p3", "p5"):
            assert len(_prompt_responses(gw, pid)) == 1
    finally:
        gw.stop()
