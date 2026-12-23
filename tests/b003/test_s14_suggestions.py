"""S14 — suggestion chips, trailing Other, composer vs suggestion semantics."""

from __future__ import annotations

import time

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    fixture,
    suggestions_surface,
    surface_commit,
    text_delta,
    turn,
    turn_complete,
)
from helpers.b003_ui import find_desc, has_desc, texts_joined

SUGGESTIONS = [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}]


def _suggestions_surface():
    return suggestions_surface("s1", SUGGESTIONS, prompt_id="p1")


def _suggestion_fixture(extra_turns=None):
    turns = [
        turn(
            "suggested",
            [
                text_delta("Choose "),
                surface_commit("s1", _suggestions_surface(), 1),
                turn_complete(),
            ],
            "turn-suggested",
            message_id="msg-suggested",
        )
    ]
    if extra_turns:
        turns.extend(extra_turns)
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=turns,
        prompts={"p1": {"kind": "suggestions", "revision": 1}},
    )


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


def _prompt_responses(gateway, pid="p1"):
    return [
        e for e in gateway.effects()
        if e.get("effect") == "prompt_response" and e.get("promptId") == pid
    ]


def _message_posts(gateway):
    return [
        r for r in gateway.requests()
        if r.get("method", "").upper() == "POST"
        and "/v1/conversations/conv-1/messages" in (r.get("path") or "")
        and r.get("status") == 202
    ]


def test_S14_T1_suggestion_chips_render_beside_composer(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_suggestion_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("suggested")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_suggestions_s1")
            and has_desc(ns, "horizon_suggestion_s1_yes")
            and has_desc(ns, "horizon_suggestion_s1_no")
            and has_desc(ns, "horizon_suggestion_s1_other")
            and has_desc(ns, "horizon_composer_field"),
            timeout=15.0,
            description="suggestion container/chips/Other + composer",
        )
        assert has_desc(nodes, "horizon_surface_s1 open"), (
            "S14-T1: suggestion surface root not open"
        )
        yes = find_desc(nodes, "horizon_suggestion_s1_yes")[0]
        no = find_desc(nodes, "horizon_suggestion_s1_no")[0]
        other = find_desc(nodes, "horizon_suggestion_s1_other")[0]
        assert yes.clickable is True
        assert no.clickable is True
        assert other.clickable is True
        assert other.bounds[1] > yes.bounds[1], (
            f"S14-T1: Other not below Yes: other={other.bounds}, yes={yes.bounds}"
        )
        assert other.bounds[1] > no.bounds[1], (
            f"S14-T1: Other not below No: other={other.bounds}, no={no.bounds}"
        )
        composer = find_desc(nodes, "horizon_composer_field")[0]
        assert composer.enabled is True
    finally:
        gw.stop()


def test_S14_T2_composer_usable_with_suggestions_visible(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_suggestion_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("suggested")
        app.wait_desc("horizon_suggestions_s1", timeout=15.0)
        app.send_composer("typed_reply")
        gw.wait_for(
            lambda: bool(_message_posts(gw)),
            timeout=10.0,
            description="POST /v1/conversations/conv-1/messages 202",
        )
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                e.get("kind") == "message"
                and e.get("role") == "assistant"
                and "typed_reply" in (e.get("text") or "")
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="echo assistant reply for typed_reply",
        )
        app.wait_text("typed_reply", timeout=10.0)
        time.sleep(0.5)
        assert not _prompt_responses(gw, "p1"), (
            f"S14-T2: composer text answered pending prompt: {_prompt_responses(gw, 'p1')!r}"
        )
        nodes = app.dump_nodes()
        assert has_desc(nodes, "horizon_suggestions_s1") or has_desc(
            nodes, "horizon_surface_s1 open"
        ), "S14-T2: suggestions vanished after normal composer message"
        snap = gw.snapshot("conv-1").json()
        p1 = next(
            p for p in snap.get("promptStates", []) if p.get("promptId") == "p1"
        )
        assert p1.get("status") == "open", p1
    finally:
        gw.stop()


def test_S14_T3_suggestion_tap_submits_single_response(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_suggestion_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("suggested")
        app.wait_desc("horizon_suggestions_s1", timeout=15.0)
        app.wait_desc("horizon_suggestion_s1_yes", timeout=10.0)
        app.tap_desc("horizon_suggestion_s1_yes")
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
        assert len(responses) == 1, f"S14-T3: expected 1 response, got {responses!r}"
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "suggestion", answer
        assert answer.get("suggestionId") == "yes", answer

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "settled"
                for p in s.get("promptStates", [])
            ),
            timeout=10.0,
            description="p1 settled in snapshot",
        )
        p1 = next(
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        )
        assert p1["status"] == "settled", p1

        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 settled")
            and not any(
                n.clickable for n in find_desc(ns, "horizon_suggestion_s1_")
            ),
            timeout=10.0,
            description="settled suggestions read-only (no clickable chips)",
        )
        assert has_desc(nodes, "horizon_surface_s1 settled")
        clickable = [
            n for n in find_desc(nodes, "horizon_suggestion_s1_") if n.clickable
        ]
        assert not clickable, f"S14-T3: clickable chips remained: {clickable!r}"
        assert "Yes" in texts_joined(nodes)
    finally:
        gw.stop()


def test_S14_T3_suggestion_tap_submits_single_response_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "suggestedc",
                    [
                        surface_commit("s1", _suggestions_surface(), 1),
                        turn_complete(),
                    ],
                    "turn-sugc",
                    message_id="msg-sugc",
                )
            ],
            prompts={"p1": {"kind": "suggestions", "revision": 1}},
        )
    )
    try:
        resp = gw.post_message(
            "conv-1",
            "suggestedc",
            client_msg_id="cm-sugc",
            idempotency_key="cm-sugc",
        )
        assert resp.status_code == 202, resp.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "open"
                for p in s.get("promptStates", [])
            ),
            timeout=10.0,
            description="p1 suggestions open",
        )

        def post(key, answer):
            body = {
                "clientMsgId": key,
                "promptRevision": 1,
                "answer": answer,
            }
            return gw.post_prompt_response("conv-1", "p1", body, idem_key=key)

        r_unknown = post(
            "bad-maybe", {"kind": "suggestion", "suggestionId": "maybe"}
        )
        assert r_unknown.status_code in (400, 422), r_unknown.text
        assert (
            (r_unknown.json().get("detail") or {}).get("code") == "invalid_answer"
        ), r_unknown.text
        r_both = post(
            "bad-both",
            {
                "kind": "suggestion",
                "suggestionId": "yes",
                "otherText": "x",
            },
        )
        assert r_both.status_code in (400, 422), r_both.text
        assert (r_both.json().get("detail") or {}).get("code") == "invalid_answer"
        time.sleep(0.3)
        assert not _prompt_responses(gw, "p1")
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 1, snap

        body_ok = {
            "clientMsgId": "sug-1",
            "promptRevision": 1,
            "answer": {"kind": "suggestion", "suggestionId": "yes"},
        }
        r1 = gw.post_prompt_response("conv-1", "p1", body_ok, idem_key="sug-1")
        assert r1.status_code == 200, r1.text
        j1 = r1.json()
        assert j1.get("status") == "settled", j1
        canon = (j1.get("settlement") or {}).get("answer") or {}
        assert canon.get("kind") == "suggestion", canon
        assert canon.get("suggestionId") == "yes", canon

        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        r2 = gw.post_prompt_response("conv-1", "p1", body_ok, idem_key="sug-1")
        assert r2.status_code == 200, r2.text
        assert r2.json() == j1, (
            f"S14-T3 contract: idempotent replay changed body: {r2.json()} vs {j1}"
        )
        time.sleep(0.3)
        assert len(_prompt_responses(gw, "p1")) == 1, gw.effects()

        conflict_body = {
            "clientMsgId": "sug-1",
            "promptRevision": 1,
            "answer": {"kind": "suggestion", "suggestionId": "no"},
        }
        r3 = gw.post_prompt_response(
            "conv-1", "p1", conflict_body, idem_key="sug-1"
        )
        assert r3.status_code == 409, r3.text
        assert r3.json()["detail"]["code"] == "idempotency_conflict", r3.text
    finally:
        gw.stop()


def test_S14_T4_typed_reply_sends_normal_message(
    app, gateway_factory
) -> None:
    typed_turn = turn(
        "my_typed_reply",
        [text_delta("ack reply"), turn_complete()],
        "turn-typed",
        message_id="msg-typed",
    )
    gw = gateway_factory(_suggestion_fixture(extra_turns=[typed_turn]))
    try:
        app.boot_paired(gw)
        app.send_composer("suggested")
        app.wait_desc("horizon_suggestions_s1", timeout=15.0)
        app.send_composer("my_typed_reply")
        gw.wait_for(
            lambda: bool(_message_posts(gw)),
            timeout=10.0,
            description="POST /v1/conversations/conv-1/messages 202",
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                e.get("kind") == "message"
                and e.get("role") == "assistant"
                and "ack reply" in (e.get("text") or "")
                for e in s.get("entries", [])
            )
            and any(
                e.get("kind") == "message"
                and e.get("role") == "user"
                and "my_typed_reply" in (e.get("text") or "")
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="typed reply turn complete with ack reply",
        )
        app.wait_text("ack reply", timeout=10.0)
        nodes = app.dump_nodes()
        joined = texts_joined(nodes)
        assert "ack reply" in joined, (
            f"S14-T4: assistant ack reply missing from thread: {joined!r}"
        )
        assert "my_typed_reply" in joined, (
            f"S14-T4: user typed reply missing from thread: {joined!r}"
        )
        time.sleep(0.3)
        assert not _prompt_responses(gw, "p1"), (
            f"S14-T4: typed composer reply answered prompt p1: {gw.effects()!r}"
        )
        p1 = next(
            p for p in snap.get("promptStates", []) if p.get("promptId") == "p1"
        )
        assert p1.get("status") == "open", p1
    finally:
        gw.stop()
