"""S18 — network-cut partial readability, retry recovery, queue contracts."""

from __future__ import annotations

import json
import time
from urllib.parse import quote

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    approval_surface,
    barrier,
    fixture,
    form_surface,
    plain_text_surface,
    single_select_surface,
    surface_begin,
    surface_commit,
    surface_part,
    text_delta,
    turn,
    turn_complete,
)
from helpers.b003_gateway import collect_sse
from helpers.b003_ui import app_alive, find_desc, has_desc, texts_joined

OPTIONS_AB = [{"id": "a", "label": "Alpha"}, {"id": "b", "label": "Beta"}]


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


def _turn_state(snapshot, turn_id):
    for item in snapshot.get("activeTurns", []):
        if item.get("turnId") == turn_id:
            return item.get("state")
    return None


def _inside_nodes(nodes, root_bounds):
    x1, y1, x2, y2 = root_bounds
    return [
        n for n in nodes
        if x1 <= n.center[0] <= x2 and y1 <= n.center[1] <= y2
    ]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _wait_retry_ui(app, label: str):
    return app.wait_nodes(
        lambda ns: has_desc(ns, "horizon_retry_button")
        and not has_desc(ns, "horizon_chat_streaming"),
        timeout=15.0,
        description=f"{label}: retry button visible, streaming gone",
    )


def _stream_status(gateway, cid: str, after: str) -> int:
    path = f"/v1/conversations/{cid}/events?after=" + quote(str(after), safe="")
    with gateway.client() as client:
        with client.stream(
            "GET", path, headers={"Accept": "text/event-stream"}
        ) as resp:
            return resp.status_code


def test_S18_T1_network_cut_after_text_partial_readable(
    app, gateway_factory
) -> None:
    events = (
        [text_delta(f"w{i:02d} ") for i in range(1, 6)]
        + [
            barrier("cut_text"),
            text_delta("w06 "),
            text_delta("w07 "),
            turn_complete(),
        ]
    )
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[turn("cut_text", events, "turn-cut1", message_id="msg-cut1")],
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("cut_text")
        gw.wait_barrier("cut_text", timeout=15)
        app.wait_nodes(
            lambda ns: all(f"w{i:02d}" in texts_joined(ns) for i in range(1, 6)),
            timeout=10.0,
            description="w01..w05 visible before cut",
        )
        nodes = app.dump_nodes()
        joined = texts_joined(nodes)
        for i in range(1, 6):
            assert f"w{i:02d}" in joined, (
                f"S18-T1: w{i:02d} missing before cut: {joined!r}"
            )
        assert "w06" not in joined and "w07" not in joined, (
            f"S18-T1: post-barrier deltas appeared before cut: {joined!r}"
        )
        assert has_desc(nodes, "horizon_chat_streaming"), (
            "S18-T1: streaming marker missing before cut"
        )

        gw.stop()
        nodes = _wait_retry_ui(app, "S18-T1")
        joined = texts_joined(nodes)
        for i in range(1, 6):
            assert f"w{i:02d}" in joined, (
                f"S18-T1: partial text w{i:02d} lost after cut: {joined!r}"
            )
        assert has_desc(nodes, "horizon_chat_screen"), (
            "S18-T1: chat screen missing after cut"
        )
        surface_nodes = find_desc(nodes, "horizon_surface_")
        assert not surface_nodes, (
            f"S18-T1: unexpected surface nodes after cut: {surface_nodes!r}"
        )
        assert app_alive(app.device), "S18-T1: app process not alive after cut"
    finally:
        gw.stop()


def test_S18_T2_network_cut_mid_surface_no_torn_card_retry(
    app, gateway_factory
) -> None:
    surface = single_select_surface("s1", OPTIONS_AB, prompt_id="p1")
    events = [
        text_delta("Partial surface turn"),
        surface_begin("s1", 1),
        surface_part("s1", '{"componentType":"single_select"', 1),
        surface_part("s1", ',"props":{"title":"Choose one"}}', 1),
        barrier("cut_surface"),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn("cut_surface", events, "turn-cut2", message_id="msg-cut2")
            ],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("cut_surface")
        gw.wait_barrier("cut_surface", timeout=15)
        app.wait_nodes(
            lambda ns: "Partial surface turn" in texts_joined(ns),
            timeout=10.0,
            description="partial surface turn text visible",
        )
        nodes = app.dump_nodes()
        assert not find_desc(nodes, "horizon_surface_s1"), (
            f"S18-T2: surface rendered before commit: "
            f"{find_desc(nodes, 'horizon_surface_s1')!r}"
        )
        assert not find_desc(nodes, "horizon_choice_s1_"), (
            f"S18-T2: choice controls rendered before commit: "
            f"{find_desc(nodes, 'horizon_choice_s1_')!r}"
        )
        assert "Partial surface turn" in texts_joined(nodes), (
            f"S18-T2: partial text missing before cut: {texts_joined(nodes)!r}"
        )

        gw.stop()
        nodes = _wait_retry_ui(app, "S18-T2")
        assert not find_desc(nodes, "horizon_surface_s1"), (
            f"S18-T2: torn surface card appeared after cut: "
            f"{find_desc(nodes, 'horizon_surface_s1')!r}"
        )
        retry = find_desc(nodes, "horizon_retry_button")
        assert retry, "S18-T2: retry button missing"
        assert retry[0].clickable is True, (
            f"S18-T2: retry button not clickable: {retry[0]!r}"
        )
        assert "Partial surface turn" in texts_joined(nodes), (
            f"S18-T2: partial text lost after cut: {texts_joined(nodes)!r}"
        )
        assert has_desc(nodes, "horizon_chat_screen"), (
            "S18-T2: chat screen missing after cut"
        )
        assert app_alive(app.device), "S18-T2: app process not alive after cut"
    finally:
        gw.stop()


def test_S18_T3_settled_and_pending_cards_survive_drop(
    app, gateway_factory
) -> None:
    turns = [
        turn(
            "settled_card",
            [
                surface_commit(
                    "s1",
                    single_select_surface("s1", OPTIONS_AB, prompt_id="p1"),
                    1,
                ),
                turn_complete(),
            ],
            "turn-scard",
            message_id="msg-scard",
        ),
        turn(
            "pending_card",
            [
                surface_commit(
                    "s2",
                    approval_surface("s2", prompt_id="p2", title="Approve?"),
                    1,
                ),
                turn_complete(),
            ],
            "turn-pcard",
            message_id="msg-pcard",
        ),
        turn(
            "cut3",
            [
                text_delta("Before drop "),
                barrier("cut3"),
                text_delta("after"),
                turn_complete(),
            ],
            "turn-cut3",
            message_id="msg-cut3",
        ),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=turns,
            prompts={
                "p1": {"kind": "single_select", "revision": 1},
                "p2": {"kind": "approval", "revision": 1},
            },
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("settled_card")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.tap_desc("horizon_choice_s1_option_a")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_a"))
            and find_desc(ns, "horizon_choice_s1_option_a")[0].selected,
            timeout=10.0,
            description="option a selected",
        )
        app.tap_desc("horizon_choice_s1_send")
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "settled"
                for p in s.get("promptStates", [])
            ),
            timeout=10.0,
            description="p1 settled",
        )

        app.send_composer("pending_card")
        app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s2 open")
            and bool(find_desc(ns, "horizon_approval_s2_approve"))
            and bool(find_desc(ns, "horizon_approval_s2_deny"))
            and find_desc(ns, "horizon_approval_s2_approve")[0].clickable,
            timeout=15.0,
            description="pending approval card open",
        )

        app.send_composer("cut3")
        gw.wait_barrier("cut3", timeout=15)
        gw.stop()
        nodes = _wait_retry_ui(app, "S18-T3")
        assert has_desc(nodes, "horizon_surface_s1 settled"), (
            "S18-T3: settled card lost after drop"
        )
        assert not find_desc(nodes, "horizon_choice_s1_option_"), (
            f"S18-T3: settled card re-opened options: "
            f"{find_desc(nodes, 'horizon_choice_s1_option_')!r}"
        )
        assert not find_desc(nodes, "horizon_choice_s1_send"), (
            "S18-T3: settled card re-opened send control"
        )
        assert has_desc(nodes, "horizon_surface_s2 open"), (
            "S18-T3: pending card lost after drop"
        )
        approve = find_desc(nodes, "horizon_approval_s2_approve")
        deny = find_desc(nodes, "horizon_approval_s2_deny")
        assert approve and approve[0].clickable is True, approve
        assert deny and deny[0].clickable is True, deny
        assert "Before drop" in texts_joined(nodes), (
            f"S18-T3: partial text missing after drop: {texts_joined(nodes)!r}"
        )
        assert app_alive(app.device), "S18-T3: app process not alive after drop"
    finally:
        gw.stop()


def test_S18_T4_retry_recovers_without_duplication(
    app, gateway_factory
) -> None:
    events = [
        text_delta("half_1 "),
        text_delta("half_2 "),
        barrier("cut4"),
        text_delta("half_3 "),
        text_delta("half_4 "),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn("recover_turn", events, "turn-rec", message_id="msg-rec")
            ],
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("recover_turn")
        gw.wait_barrier("cut4", timeout=15)
        app.wait_nodes(
            lambda ns: "half_1" in texts_joined(ns)
            and "half_2" in texts_joined(ns),
            timeout=10.0,
            description="half_1 and half_2 visible before cut",
        )
        joined = texts_joined(app.dump_nodes())
        assert "half_1" in joined and "half_2" in joined, joined
        assert "half_3" not in joined and "half_4" not in joined, joined

        gw.stop()
        _wait_retry_ui(app, "S18-T4")
        gw.restart()
        gw.release_barrier("cut4")
        app.tap_desc("horizon_retry_button")
        app.wait_nodes(
            lambda ns: "half_4" in texts_joined(ns)
            and not has_desc(ns, "horizon_chat_streaming"),
            timeout=15.0,
            description="half_4 visible and streaming marker gone",
        )
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-rec") == "complete",
            timeout=15.0,
            description="turn-rec complete after retry",
        )

        nodes = app.dump_nodes()
        msg_nodes = find_desc(nodes, "horizon_message_msg-rec")
        assert len(msg_nodes) == 1, (
            f"S18-T4: expected one message container for msg-rec, got "
            f"{msg_nodes!r}"
        )
        inside = _inside_nodes(nodes, msg_nodes[0].bounds)
        text = _norm(texts_joined(inside))
        if not text:
            text = _norm(msg_nodes[0].text or texts_joined(nodes))
        for token in ("half_1", "half_2", "half_3", "half_4"):
            assert text.count(token) == 1, (
                f"S18-T4: token {token!r} count != 1 in message text: "
                f"{text!r}"
            )
        assert "half_1 half_2 half_3 half_4" in text, (
            f"S18-T4: recovered text out of order: {text!r}"
        )

        all_effects = gw.effects()
        started = [
            e for e in all_effects
            if e.get("effect") == "turn_started"
            and e.get("turnId") == "turn-rec"
        ]
        assert len(started) == 1, (
            f"S18-T4: turn_started for turn-rec count != 1: {all_effects!r}"
        )
        all_started = [
            e for e in all_effects if e.get("effect") == "turn_started"
        ]
        assert len(all_started) == 1, (
            f"S18-T4: duplicate turn started on retry: {all_started!r}"
        )
        msg_posts = [
            r for r in gw.requests()
            if r.get("method", "").upper() == "POST"
            and "/v1/conversations/conv-1/messages" in (r.get("path") or "")
            and r.get("status") == 202
        ]
        assert msg_posts, (
            f"S18-T4: no accepted POST /messages in request log: "
            f"{gw.requests()!r}"
        )
        bad_posts = [
            r for r in gw.requests()
            if r.get("method", "").upper() == "POST"
            and "/v1/conversations/conv-1/messages" in (r.get("path") or "")
            and r.get("status") != 202
        ]
        assert not bad_posts, (
            f"S18-T4: failed /messages POST on retry: {bad_posts!r}"
        )
    finally:
        gw.stop()


def _check_replay_stream(records, expected_deltas, label: str) -> list:
    events = [
        rec for rec in records if isinstance(rec.get("data"), dict)
    ]
    ids = [rec.get("id") for rec in events]
    assert all(ids), (
        f"{label}: replayable event missing id: {events!r}"
    )
    assert len(ids) == len(set(ids)), (
        f"{label}: duplicate event id in replay: {ids!r}"
    )
    for left, right in zip(ids, ids[1:]):
        if str(left).isdigit() and str(right).isdigit():
            assert int(left) < int(right), (
                f"{label}: event ids not strictly increasing: {ids!r}"
            )
        else:
            assert str(left) < str(right), (
                f"{label}: event ids not strictly increasing: {ids!r}"
            )
    seen = set()
    for rec in events:
        data = rec["data"]
        key = (
            data.get("type"),
            json.dumps(data.get("payload") or {}, sort_keys=True),
        )
        assert key not in seen, (
            f"{label}: duplicate event content in stream: {rec!r}"
        )
        seen.add(key)
    types = [rec["data"].get("type") for rec in events]
    assert "surface_commit" in types, f"{label}: missing surface_commit: {types}"
    assert "turn_complete" in types, f"{label}: missing turn_complete: {types}"
    deltas = [
        (rec["data"].get("payload") or {}).get("text")
        for rec in events
        if rec["data"].get("type") == "text_delta"
    ]
    assert deltas == expected_deltas, (
        f"{label}: text_delta mismatch: {deltas!r} != {expected_deltas!r}"
    )
    return ids


def test_S18_T4_retry_recovers_without_duplication_replay_contract(
    gateway_factory,
) -> None:
    expected = [f"r{i} " for i in range(1, 6)]
    events = (
        [text_delta(text) for text in expected]
        + [
            surface_commit(
                "s1", plain_text_surface("s1", text="Replay body"), 1
            ),
            turn_complete(),
        ]
    )
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "replay_turn",
                    events,
                    "turn-replay",
                    message_id="msg-replay",
                )
            ],
        )
    )
    try:
        r0 = gw.snapshot("conv-1")
        watermark = ""
        if r0.status_code == 200:
            watermark = r0.json().get("eventWatermark") or ""
        else:
            assert r0.status_code == 404, r0.text

        resp = gw.post_message(
            "conv-1",
            "replay_turn",
            client_msg_id="cm-replay",
            idempotency_key="cm-replay",
        )
        assert resp.status_code == 202, resp.text
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-replay") == "complete",
            timeout=10.0,
            description="turn-replay complete",
        )
        recs1 = collect_sse(
            gw,
            "conv-1",
            after=watermark,
            stop_types={"turn_complete"},
            timeout=5.0,
        )
        recs2 = collect_sse(
            gw,
            "conv-1",
            after=watermark,
            stop_types={"turn_complete"},
            timeout=5.0,
        )
        ids1 = _check_replay_stream(recs1, expected, "S18-T4 replay stream 1")
        ids2 = _check_replay_stream(recs2, expected, "S18-T4 replay stream 2")
        assert ids1 == ids2, (
            f"S18-T4 replay: reconnect from last event id changed stream: "
            f"{ids1!r} vs {ids2!r}"
        )

        with gw.client() as client:
            unknown = client.get(
                "/v1/conversations/conv-1/events?after=not-a-real-cursor"
            )
        assert unknown.status_code == 409, unknown.text
        detail = unknown.json().get("detail") or {}
        assert detail.get("code") == "unknown_cursor", unknown.text
        assert detail.get("resyncRequired") is True, unknown.text

        started = [
            e for e in gw.effects() if e.get("effect") == "turn_started"
        ]
        assert len(started) == 1, (
            f"S18-T4 replay: expected one turn_started, got {started!r}"
        )
        wm = snap.get("eventWatermark")
        assert wm not in (None, ""), snap
        assert _stream_status(gw, "conv-1", str(wm)) == 200, (
            f"S18-T4 replay: snapshot eventWatermark {wm!r} not accepted"
        )
    finally:
        gw.stop()


def test_S18_T4_retry_recovers_without_duplication_queue_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "open_form_q",
                    [
                        surface_commit(
                            "s1",
                            form_surface(
                                "s1",
                                [
                                    {
                                        "id": "name",
                                        "label": "Name",
                                        "type": "text",
                                        "required": True,
                                    }
                                ],
                                prompt_id="p1",
                            ),
                            1,
                        ),
                        turn_complete(),
                    ],
                    "turn-formq",
                    message_id="msg-formq",
                )
            ],
            prompts={"p1": {"kind": "form", "revision": 1}},
        )
    )
    try:
        queued = {
            "M1": "2026-12-23T00:00:01Z",
            "M2": "2026-12-23T00:00:02Z",
            "M3": "2026-12-23T00:00:03Z",
        }
        receipts = {}
        for idx, text_value in enumerate(("M1", "M2", "M3")):
            key = f"cm-m{idx + 1}"
            r = gw.post_message(
                "conv-1",
                text_value,
                client_msg_id=key,
                queued_at=queued[text_value],
                idempotency_key=key,
            )
            assert r.status_code == 202, r.text
            body = r.json()
            assert body.get("accepted") is True, body
            assert body.get("inputId") and body.get("turnId"), body
            receipts[text_value] = body

        r_retry = gw.post_message(
            "conv-1",
            "M1",
            client_msg_id="cm-m1",
            queued_at=queued["M1"],
            idempotency_key="cm-m1",
        )
        assert r_retry.status_code == 202, r_retry.text
        assert r_retry.json() == receipts["M1"], (
            f"S18-T4 queue: M1 retry changed receipt: "
            f"{r_retry.json()} vs {receipts['M1']}"
        )
        turn_m1 = receipts["M1"]["turnId"]

        def _user_texts(s):
            return [
                e.get("text")
                for e in s.get("entries", [])
                if e.get("kind") == "message" and e.get("role") == "user"
            ]

        _wait_effects(
            gw,
            lambda effs: len(
                [
                    e for e in effs
                    if e.get("effect") == "turn_started"
                    and e.get("turnId") == turn_m1
                ]
            ) == 1,
            timeout=10.0,
            description="turn_started for M1 turn",
        )
        time.sleep(0.2)
        started_m1 = [
            e for e in gw.effects()
            if e.get("effect") == "turn_started"
            and e.get("turnId") == turn_m1
        ]
        assert len(started_m1) == 1, (
            f"S18-T4 queue: retry started a second turn: {started_m1!r}"
        )

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: all(
                t in _user_texts(s) for t in ("M1", "M2", "M3")
            ),
            timeout=10.0,
            description="M1, M2, M3 user messages in snapshot",
        )
        user = _user_texts(snap)
        positions = [user.index(t) for t in ("M1", "M2", "M3")]
        assert positions == sorted(positions), (
            f"S18-T4 queue: user messages not FIFO: {user!r}"
        )

        started_before = [
            e for e in gw.effects() if e.get("effect") == "turn_started"
        ]
        r_conflict = gw.post_message(
            "conv-1",
            "DIFFERENT_TEXT",
            client_msg_id="cm-m2",
            queued_at=queued["M2"],
            idempotency_key="cm-m2",
        )
        assert r_conflict.status_code == 409, r_conflict.text
        assert (
            r_conflict.json()["detail"]["code"] == "idempotency_conflict"
        ), r_conflict.text
        time.sleep(0.3)
        started_after = [
            e for e in gw.effects() if e.get("effect") == "turn_started"
        ]
        assert len(started_after) == len(started_before), (
            f"S18-T4 queue: idempotency conflict added a turn: "
            f"{started_before!r} -> {started_after!r}"
        )
        snap = gw.snapshot("conv-1").json()
        user = _user_texts(snap)
        assert "M2" in user and "DIFFERENT_TEXT" not in user, (
            f"S18-T4 queue: M2 overwritten by conflict: {user!r}"
        )

        r4 = gw.post_message(
            "conv-1",
            "M4",
            client_msg_id="cm-m4",
            queued_at="2026-12-23T00:00:04Z",
            idempotency_key="cm-m4",
        )
        assert r4.status_code == 202, r4.text
        turn_m4 = r4.json().get("turnId")
        assert turn_m4, r4.json()
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "turn_started"
                and e.get("turnId") == turn_m4
                for e in effs
            ),
            timeout=10.0,
            description="M4 turn started after failed head",
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: "M4" in _user_texts(s),
            timeout=10.0,
            description="M4 user entry after failed head",
        )
        user = _user_texts(snap)
        positions = [user.index(t) for t in ("M1", "M2", "M3", "M4")]
        assert positions == sorted(positions), (
            f"S18-T4 queue: M4 out of order: {user!r}"
        )
        r_form = gw.post_message(
            "conv-1",
            "open_form_q",
            client_msg_id="cm-formq",
            idempotency_key="cm-formq",
        )
        assert r_form.status_code == 202, r_form.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "open"
                for p in s.get("promptStates", [])
            )
            and s.get("pendingCount") == 1,
            timeout=10.0,
            description="form prompt p1 open with pendingCount 1",
        )
        stale_body = {
            "clientMsgId": "stale-q",
            "promptRevision": 99,
            "answer": {"kind": "form", "fields": {"name": "Ada"}},
        }
        r_stale = gw.post_prompt_response(
            "conv-1", "p1", stale_body, idem_key="stale-q"
        )
        assert r_stale.status_code == 409, r_stale.text
        assert (
            r_stale.json()["detail"]["code"] == "stale_revision"
        ), r_stale.text
        time.sleep(0.2)
        assert not [
            e for e in gw.effects()
            if e.get("effect") == "prompt_response"
            and e.get("promptId") == "p1"
        ], gw.effects()
        snap = gw.snapshot("conv-1").json()
        p1 = next(
            p for p in snap.get("promptStates", [])
            if p.get("promptId") == "p1"
        )
        assert p1.get("status") == "open", p1
        assert snap.get("pendingCount") == 1, snap

        ok_body = {
            "clientMsgId": "ok-q",
            "promptRevision": 1,
            "answer": {"kind": "form", "fields": {"name": "Ada"}},
        }
        r_ok = gw.post_prompt_response(
            "conv-1", "p1", ok_body, idem_key="ok-q"
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json().get("status") == "settled", r_ok.text
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response"
                and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "settled"
                for p in s.get("promptStates", [])
            )
            and s.get("pendingCount") == 0,
            timeout=10.0,
            description="p1 settled and pendingCount 0",
        )
        r5 = gw.post_message(
            "conv-1",
            "M5",
            client_msg_id="cm-m5",
            queued_at="2026-12-23T00:00:05Z",
            idempotency_key="cm-m5",
        )
        assert r5.status_code == 202, r5.text
        turn_m5 = r5.json().get("turnId")
        assert turn_m5, r5.json()
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "turn_started"
                and e.get("turnId") == turn_m5
                for e in effs
            ),
            timeout=10.0,
            description="M5 turn started after prompt resolution",
        )
    finally:
        gw.stop()
