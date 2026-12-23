"""S11 — streaming text and surfaces (frozen B003 contract)."""

from __future__ import annotations

import json
import socket
import ssl
import time

import httpx
import pytest

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    approval_surface,
    barrier,
    clarification_surface,
    fixture,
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
from helpers.b003_ui import (
    find_desc,
    has_desc,
    texts_joined,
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


def _events_of_type(records, etype):
    return [
        r for r in records
        if isinstance(r.get("data"), dict) and r["data"].get("type") == etype
    ]


def _turn_state(snapshot, turn_id):
    for item in snapshot.get("activeTurns", []):
        if item.get("turnId") == turn_id:
            return item.get("state")
    return None


def _text_deltas(records):
    out = []
    for rec in _events_of_type(records, "text_delta"):
        payload = rec["data"].get("payload") or {}
        out.append(payload.get("text"))
    return out


def test_S11_T1_stream_text_delta_progressive(app, gateway_factory) -> None:
    deltas = [text_delta(f"w{i:02d} ") for i in range(1, 21)]
    events = deltas[:10] + [barrier("mid_text")] + deltas[10:] + [turn_complete()]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[turn("stream20", events, "turn-t1", message_id="msg-1")],
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("stream20")
        gw.wait_barrier("mid_text", timeout=15)

        nodes = app.dump_nodes()
        joined = texts_joined(nodes)
        for i in range(1, 11):
            assert f"w{i:02d}" in joined, (
                f"S11-T1: expected w{i:02d} in partial stream text; got {joined!r}"
            )
        for i in range(11, 21):
            assert f"w{i:02d}" not in joined, (
                f"S11-T1: w{i:02d} appeared before barrier release; got {joined!r}"
            )
        assert has_desc(nodes, "horizon_chat_streaming"), (
            "S11-T1: horizon_chat_streaming marker missing while mid-stream"
        )

        gw.release_barrier("mid_text")
        app.wait_nodes(
            lambda ns: "w20" in texts_joined(ns)
            and not has_desc(ns, "horizon_chat_streaming"),
            timeout=15.0,
            description="w20 visible and streaming marker removed",
        )
        nodes = app.dump_nodes()
        msg_nodes = find_desc(nodes, "horizon_message_msg-1")
        if msg_nodes:
            x1, y1, x2, y2 = msg_nodes[0].bounds
            inside = [
                n for n in nodes
                if x1 <= n.center[0] <= x2 and y1 <= n.center[1] <= y2
            ]
            order_text = texts_joined(inside) or texts_joined(nodes)
        else:
            order_text = texts_joined(nodes)
        positions = [order_text.index(f"w{i:02d}") for i in range(1, 21)]
        assert positions == sorted(positions), (
            f"S11-T1: delta tokens out of order: {positions} in {order_text!r}"
        )
    finally:
        gw.stop()


def test_S11_T1_stream_text_delta_progressive_framing_contract(
    gateway_factory,
) -> None:
    events = [text_delta(f"u{i:02d} ") for i in range(1, 20)]
    events.append(text_delta("héllo-🚀"))
    events.append(turn_complete())
    expected = [f"u{i:02d} " for i in range(1, 20)] + ["héllo-🚀"]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "stream20u",
                    events,
                    "turn-t1c",
                    message_id="msg-1",
                )
            ],
        ),
        env_overrides={"HORIZON_SSE_HEARTBEAT_SECONDS": "0.2"},
    )
    try:
        resp = gw.post_message(
            "conv-1",
            "stream20u",
            client_msg_id="cm-1",
            queued_at="2026-12-23T00:00:00Z",
            idempotency_key="cm-1",
        )
        assert resp.status_code == 202, resp.text
        body = resp.json()
        assert body.get("accepted") is True
        assert body.get("conversationId") == "conv-1"
        assert body.get("inputId")
        assert body.get("turnId") == "turn-t1c"

        # Raw TLS socket, reading the response one byte at a time.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection(("127.0.0.1", gw.port), timeout=5.0)
        sock = ctx.wrap_socket(raw, server_hostname="127.0.0.1")
        try:
            sock.settimeout(0.25)
            request = (
                "GET /v1/conversations/conv-1/events?after= HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{gw.port}\r\n"
                f"Authorization: Bearer {gw.bearer}\r\n"
                "Accept: text/event-stream\r\n"
                "Connection: close\r\n\r\n"
            )
            sock.sendall(request.encode("utf-8"))
            head_buf = b""
            while b"\r\n\r\n" not in head_buf:
                chunk = sock.recv(1)
                if not chunk:
                    raise HarnessError("SSE socket closed before headers")
                head_buf += chunk
            head, rest = head_buf.split(b"\r\n\r\n", 1)
            head_text = head.decode("iso-8859-1", errors="replace")
            status_line = head_text.splitlines()[0]
            assert " 200 " in status_line, f"SSE status line: {status_line!r}"
            headers_l = head_text.lower()
            assert "content-type: text/event-stream" in headers_l, (
                f"SSE Content-Type not text/event-stream; headers: {head_text!r}"
            )

            chunked = "transfer-encoding: chunked" in headers_l
            pending = rest
            buf = b""
            records = []
            saw_heartbeat_after_complete = False
            turn_completed = False
            complete_at = None

            def pump() -> None:
                nonlocal pending, buf
                if not chunked:
                    buf += pending
                    pending = b""
                    return
                while True:
                    idx = pending.find(b"\r\n")
                    if idx < 0:
                        break
                    size_line = pending[:idx].split(b";")[0].strip()
                    try:
                        size = int(size_line, 16)
                    except ValueError:
                        break
                    if size == 0:
                        pending = b""
                        break
                    end = idx + 2 + size
                    if len(pending) < end + 2:
                        break
                    buf += pending[idx + 2 : end]
                    pending = pending[end + 2 :]

            def consume() -> None:
                nonlocal buf, turn_completed, complete_at
                while b"\n\n" in buf:
                    block_b, buf = buf.split(b"\n\n", 1)
                    block = block_b.decode("utf-8")
                    if not block.strip():
                        continue
                    lines = block.split("\n")
                    non_empty = [ln for ln in lines if ln.strip()]
                    if all(ln.startswith(":") for ln in non_empty):
                        if turn_completed:
                            nonlocal_flag[0] = True
                        continue
                    rec = {"id": None, "data_text": "", "lines": lines}
                    data_lines = []
                    for line in lines:
                        if line.startswith("id:"):
                            rec["id"] = line[3:].strip()
                        elif line.startswith("data:"):
                            value = line[5:]
                            if value.startswith(" "):
                                value = value[1:]
                            data_lines.append(value)
                    rec["data_text"] = "\n".join(data_lines)
                    rec["data"] = json.loads(rec["data_text"])
                    records.append(rec)
                    if rec["data"].get("type") == "turn_complete":
                        turn_completed = True
                        complete_at = time.monotonic()

            nonlocal_flag = [False]
            pump()
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                consume()
                saw_heartbeat_after_complete = nonlocal_flag[0]
                if (
                    len(_events_of_type(records, "text_delta")) >= 20
                    and turn_completed
                    and saw_heartbeat_after_complete
                ):
                    break
                try:
                    chunk = sock.recv(1)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                pending += chunk
                pump()

            if turn_completed and not saw_heartbeat_after_complete:
                # Allow up to 3s after turn_complete for a heartbeat comment.
                extra_deadline = (complete_at or time.monotonic()) + 3.0
                while time.monotonic() < extra_deadline and not saw_heartbeat_after_complete:
                    consume()
                    saw_heartbeat_after_complete = nonlocal_flag[0]
                    if saw_heartbeat_after_complete:
                        break
                    try:
                        chunk = sock.recv(1)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    pending += chunk
                    pump()
        finally:
            sock.close()

        deltas = _text_deltas(records)
        assert deltas == expected, (
            f"S11-T1 framing: text_delta order/text mismatch:\n{deltas!r}"
        )
        for rec in _events_of_type(records, "text_delta"):
            assert "\n" not in rec["data_text"], "data JSON must be single-line"
            data = rec["data"]
            assert data.get("version") == "a2ui_v1"
            assert data.get("messageId") == "msg-1"
            assert data.get("conversationId") == "conv-1"
            assert rec["id"], "replayable text_delta must carry an id: line"
        completes = _events_of_type(records, "turn_complete")
        assert len(completes) >= 1, "turn_complete event not received"
        assert saw_heartbeat_after_complete, (
            "S11-T1 framing: no ':' heartbeat comment observed within 3s "
            "after turn_complete (HORIZON_SSE_HEARTBEAT_SECONDS=0.2)"
        )

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-t1c") == "complete",
            timeout=5.0,
            description="turn-t1c complete in snapshot",
        )
        assert _turn_state(snap, "turn-t1c") == "complete"

        with httpx.Client(verify=False, base_url=gw.base_url, timeout=15.0) as c:
            for hdrs in (
                {},
                {"Authorization": "Bearer wrong-token-leakcheck"},
            ):
                r = c.get("/v1/conversations/conv-1/events", headers=hdrs)
                assert r.status_code == 401, (
                    f"expected 401 for events auth={hdrs}, got {r.status_code}"
                )
                assert "text/event-stream" not in r.headers.get(
                    "content-type", ""
                ).lower()
                body_text = r.text
                assert gw.bearer not in body_text
                assert "wrong-token-leakcheck" not in body_text
            r = c.post(
                "/v1/conversations/conv-1/messages",
                json={
                    "clientMsgId": "cm-noauth",
                    "text": "stream20u",
                    "queuedAt": "2026-12-23T00:00:00Z",
                },
                headers={"Idempotency-Key": "cm-noauth"},
            )
            assert r.status_code == 401
    finally:
        gw.stop()


def test_S11_T1_stream_text_delta_progressive_idempotent_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[
                turn(
                    "idem",
                    [text_delta("once"), turn_complete()],
                    "turn-idem",
                    message_id="msg-idem",
                )
            ],
        )
    )
    try:
        r1 = gw.post_message(
            "conv-1",
            "idem",
            client_msg_id="cm-idem",
            queued_at="2026-12-23T00:00:00Z",
            idempotency_key="cm-idem",
        )
        assert r1.status_code == 202, r1.text
        r2 = gw.post_message(
            "conv-1",
            "idem",
            client_msg_id="cm-idem",
            queued_at="2026-12-23T00:00:00Z",
            idempotency_key="cm-idem",
        )
        assert r2.status_code == 202, r2.text
        b1, b2 = r1.json(), r2.json()
        assert b1 == b2, f"idempotent replay changed receipt: {b1} vs {b2}"
        assert b1.get("inputId") and b1.get("turnId") == "turn-idem"

        _wait_effects(
            gw,
            lambda effs: any(e.get("effect") == "turn_started" for e in effs),
            timeout=10.0,
            description="turn_started effect",
        )
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-idem") == "complete",
            timeout=10.0,
            description="idem turn complete",
        )
        started = [e for e in gw.effects() if e.get("effect") == "turn_started"]
        assert len(started) == 1, f"expected 1 turn_started, got {started!r}"

        r3 = gw.post_message(
            "conv-1",
            "idem-other",
            client_msg_id="cm-idem",
            queued_at="2026-12-23T00:00:00Z",
            idempotency_key="cm-idem",
        )
        assert r3.status_code == 409, r3.text
        assert r3.json()["detail"]["code"] == "idempotency_conflict"
    finally:
        gw.stop()


def test_S11_T2_partial_surface_hidden_until_commit(app, gateway_factory) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        prompt_id="p1",
    )
    events = [
        text_delta("Thinking "),
        surface_begin("s1", 1),
        surface_part("s1", '{"componentType":"single_select"', 1),
        barrier("pre_commit"),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            turns=[turn("staged", events, "turn-t2", message_id="msg-t2")],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("staged")
        gw.wait_barrier("pre_commit", timeout=15)

        nodes = app.dump_nodes()
        assert not has_desc(nodes, "horizon_surface_s1"), (
            "S11-T2: surface rendered before surface_commit"
        )
        assert not has_desc(nodes, "horizon_choice_s1_option_a")
        assert not has_desc(nodes, "horizon_choice_s1_option_other")
        assert not has_desc(nodes, "horizon_choice_s1_send")
        assert "Thinking" in texts_joined(nodes)
        assert has_desc(nodes, "horizon_chat_streaming")

        gw.release_barrier("pre_commit")

        def ready(ns):
            return (
                has_desc(ns, "horizon_surface_s1 open")
                and has_desc(ns, "horizon_choice_s1_option_a")
                and has_desc(ns, "horizon_choice_s1_option_b")
                and has_desc(ns, "horizon_choice_s1_option_other")
                and has_desc(ns, "horizon_choice_s1_send")
                and not has_desc(ns, "horizon_chat_streaming")
            )

        nodes = app.wait_nodes(
            ready, timeout=15.0, description="committed choice card + stream done"
        )
        assert has_desc(nodes, "horizon_surface_s1 open")
        assert has_desc(nodes, "horizon_choice_s1_option_a")
        assert has_desc(nodes, "horizon_choice_s1_option_b")
        assert has_desc(nodes, "horizon_choice_s1_option_other")
        assert has_desc(nodes, "horizon_choice_s1_send")
    finally:
        gw.stop()


def test_S11_T2_partial_surface_hidden_until_commit_contract(
    gateway_factory,
) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        prompt_id="p1",
    )
    events = [
        surface_begin("s1", 1),
        surface_part("s1", '{"componentType":"single_select"', 1),
        barrier("pre_commit_c"),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[turn("stagedc", events, "turn-t2c", message_id="msg-t2c")],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        resp = gw.post_message(
            "conv-1", "stagedc", client_msg_id="cm-t2", idempotency_key="cm-t2"
        )
        assert resp.status_code == 202, resp.text
        gw.wait_barrier("pre_commit_c", timeout=15)

        snap = gw.snapshot("conv-1").json()
        for entry in snap.get("entries", []):
            if entry.get("kind") == "surface":
                assert entry.get("id") != "s1", (
                    f"S11-T2 contract: partial surface s1 visible in snapshot: {entry}"
                )
                assert (entry.get("surface") or {}).get("surfaceId") != "s1"

        records = collect_sse(
            gw, "conv-1", after="", stop_types={"surface_part"}, timeout=5.0
        )
        types = [r["data"].get("type") for r in records if isinstance(r.get("data"), dict)]
        assert "surface_begin" in types
        assert "surface_part" in types
        assert "surface_commit" not in types

        gw.release_barrier("pre_commit_c")
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                e.get("kind") == "surface" and e.get("id") == "s1"
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="surface s1 committed in snapshot",
        )
        entry = next(
            e for e in snap["entries"]
            if e.get("kind") == "surface" and e.get("id") == "s1"
        )
        assert entry.get("status") == "open", entry
        assert entry.get("revision") == 1, entry
        assert entry.get("surface") == surface, (
            f"S11-T2 contract: snapshot surface mismatch: {entry.get('surface')!r}"
        )
        pstate = next(
            (p for p in snap.get("promptStates", []) if p.get("promptId") == "p1"),
            None,
        )
        assert pstate is not None, f"promptStates missing p1: {snap}"
        assert pstate.get("status") == "open", pstate
        assert snap.get("pendingCount") == 1, snap

        records = collect_sse(
            gw, "conv-1", after="", stop_types={"turn_complete"}, timeout=5.0
        )
        commits = _events_of_type(records, "surface_commit")
        assert commits, "replay missing surface_commit"
        commit_data = commits[-1]["data"]
        assert commit_data.get("surfaceId") == "s1"
        assert commit_data.get("revision") == 1
        assert (commit_data.get("payload") or {}).get("surface") == surface
    finally:
        gw.stop()


def test_S11_T3_surface_commit_atomic_and_tappable(app, gateway_factory) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "opt_a", "label": "Alpha"}, {"id": "opt_b", "label": "Beta"}],
        prompt_id="p1",
    )
    events = [
        barrier("pre_commit2"),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            turns=[turn("commitcard", events, "turn-t3", message_id="msg-t3")],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("commitcard")
        gw.wait_barrier("pre_commit2", timeout=15)
        gw.release_barrier("pre_commit2")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)

        app.tap_desc("horizon_choice_s1_option_opt_a")
        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_opt_a"))
            and find_desc(ns, "horizon_choice_s1_option_opt_a")[0].selected,
            timeout=10.0,
            description="option opt_a selected",
        )
        a_nodes = find_desc(nodes, "horizon_choice_s1_option_opt_a")
        b_nodes = find_desc(nodes, "horizon_choice_s1_option_opt_b")
        assert a_nodes and a_nodes[0].selected is True
        assert b_nodes and b_nodes[0].selected is False

        app.tap_desc("horizon_choice_s1_option_opt_b")
        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_opt_b"))
            and find_desc(ns, "horizon_choice_s1_option_opt_b")[0].selected,
            timeout=10.0,
            description="option opt_b selected",
        )
        a_nodes = find_desc(nodes, "horizon_choice_s1_option_opt_a")
        b_nodes = find_desc(nodes, "horizon_choice_s1_option_opt_b")
        assert b_nodes and b_nodes[0].selected is True
        assert a_nodes and a_nodes[0].selected is False
        assert has_desc(nodes, "horizon_choice_s1_option_other")
        assert has_desc(nodes, "horizon_choice_s1_send")
        assert has_desc(nodes, "horizon_composer_field")
    finally:
        gw.stop()


def test_S11_T3_surface_commit_atomic_and_tappable_contract(
    gateway_factory,
) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "opt_a", "label": "Alpha"}, {"id": "opt_b", "label": "Beta"}],
        prompt_id="p1",
    )
    events = [
        barrier("pre_commit3"),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[turn("commitcardc", events, "turn-t3c", message_id="msg-t3c")],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        resp = gw.post_message(
            "conv-1", "commitcardc", client_msg_id="cm-t3", idempotency_key="cm-t3"
        )
        assert resp.status_code == 202, resp.text
        gw.wait_barrier("pre_commit3", timeout=15)
        snap = gw.snapshot("conv-1").json()
        assert not any(
            e.get("kind") == "surface" and e.get("id") == "s1"
            for e in snap.get("entries", [])
        ), "partial surface entry present before commit"
        gw.release_barrier("pre_commit3")

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                e.get("kind") == "surface" and e.get("id") == "s1"
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="committed surface s1",
        )
        entry = next(
            e for e in snap["entries"]
            if e.get("kind") == "surface" and e.get("id") == "s1"
        )
        assert entry["surface"] == surface, (
            f"S11-T3 contract: snapshot surface mismatch: {entry['surface']!r}"
        )
        assert entry["surface"]["componentType"] == "single_select"
        assert entry["surface"]["props"] == surface["props"]
        assert entry["surface"]["promptId"] == "p1"
        assert entry["surface"]["fallbackText"] == surface["fallbackText"]

        records = collect_sse(
            gw, "conv-1", after="", stop_types={"turn_complete"}, timeout=5.0
        )
        commits = _events_of_type(records, "surface_commit")
        assert commits, "surface_commit not journaled"
        data = commits[-1]["data"]
        assert data.get("surfaceId") == "s1"
        assert data.get("revision") == 1
        assert (data.get("payload") or {}).get("surface") == surface
    finally:
        gw.stop()


def test_S11_T4_action_reaches_adapter_and_updates_thread(
    app, gateway_factory
) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "opt_a", "label": "Alpha"}, {"id": "opt_b", "label": "Beta"}],
        prompt_id="p1",
    )
    events = [
        text_delta("Pick one "),
        surface_commit("s1", surface, 1),
        turn_complete(),
    ]
    gw = gateway_factory(
        fixture(
            turns=[turn("actioncard", events, "turn-t4", message_id="msg-t4")],
            prompts={"p1": {"kind": "single_select", "revision": 1}},
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("actioncard")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.tap_desc("horizon_choice_s1_option_opt_a")
        app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_opt_a"))
            and find_desc(ns, "horizon_choice_s1_option_opt_a")[0].selected,
            timeout=10.0,
            description="opt_a selected before send",
        )
        app.tap_desc("horizon_choice_s1_send")

        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response for p1",
        )
        responses = [
            e for e in gw.effects()
            if e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
        ]
        assert len(responses) == 1, f"expected 1 prompt_response, got {responses!r}"
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "choice"
        assert answer.get("optionIds") == ["opt_a"]
        assert not answer.get("otherText")

        def settled(ns):
            return (
                has_desc(ns, "horizon_surface_s1 settled")
                and "Alpha" in texts_joined(ns)
                and not has_desc(ns, "horizon_choice_s1_option_")
                and not has_desc(ns, "horizon_choice_s1_send")
            )

        nodes = app.wait_nodes(
            settled, timeout=10.0, description="settled choice card read-only"
        )
        assert has_desc(nodes, "horizon_surface_s1 settled")
        assert "Alpha" in texts_joined(nodes)
        assert not has_desc(nodes, "horizon_choice_s1_option_")
        assert not has_desc(nodes, "horizon_choice_s1_send")
        composer = find_desc(nodes, "horizon_composer_field")
        assert composer and composer[0].enabled is True
    finally:
        gw.stop()


def test_S11_T4_action_reaches_adapter_and_updates_thread_contract(
    gateway_factory,
) -> None:
    surface = single_select_surface(
        "s1",
        [{"id": "opt_a", "label": "Alpha"}, {"id": "opt_b", "label": "Beta"}],
        prompt_id="p1",
    )
    events = [surface_commit("s1", surface, 1), turn_complete()]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[turn("actioncardc", events, "turn-t4c", message_id="msg-t4c")],
            prompts={
                "p1": {
                    "kind": "single_select",
                    "revision": 1,
                    "gatedActions": ["protected-action-1"],
                }
            },
        )
    )
    try:
        resp = gw.post_message(
            "conv-1", "actioncardc", client_msg_id="cm-t4", idempotency_key="cm-t4"
        )
        assert resp.status_code == 202, resp.text
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                e.get("kind") == "surface" and e.get("id") == "s1"
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="surface s1 present",
        )
        pstate = next(
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        )
        assert pstate.get("status") == "open"
        assert pstate.get("surfaceId") == "s1"
        prompt_id = pstate["promptId"]
        pid_rev = pstate["revision"]

        body = {
            "clientMsgId": "resp-1",
            "promptRevision": pid_rev,
            "answer": {
                "kind": "choice",
                "optionIds": ["opt_a"],
                "otherText": None,
            },
        }
        r = gw.post_prompt_response(
            "conv-1", prompt_id, body, idem_key="resp-1"
        )
        assert r.status_code == 200, r.text
        rbody = r.json()
        assert rbody.get("status") == "settled"
        assert rbody.get("promptId") == "p1"
        assert rbody.get("promptRevision") == pid_rev
        canonical = (rbody.get("settlement") or {}).get("answer") or {}
        assert canonical.get("kind") == "choice"
        assert canonical.get("optionIds") == ["opt_a"]
        assert not canonical.get("otherText")

        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: (
                next(
                    (
                        p for p in s.get("promptStates", [])
                        if p.get("promptId") == "p1"
                    ),
                    {},
                ).get("status")
                == "settled"
            ),
            timeout=10.0,
            description="prompt p1 settled in snapshot",
        )
        pstate = next(
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        )
        assert pstate["status"] == "settled"
        assert pstate["settlement"] is not None
        entry = next(
            e for e in snap["entries"]
            if e.get("kind") == "surface" and e.get("id") == "s1"
        )
        assert entry["status"] == "settled", entry
        assert snap["pendingCount"] == 0, snap

        records = collect_sse(
            gw, "conv-1", after="", stop_types={"prompt_resolved"}, timeout=5.0
        )
        resolved = _events_of_type(records, "prompt_resolved")
        assert resolved, "prompt_resolved missing from replay"
        assert (resolved[-1]["data"].get("payload") or {}).get("promptId") == "p1"

        responses = [
            e for e in gw.effects()
            if e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
        ]
        assert len(responses) == 1, f"duplicate prompt_response: {responses!r}"
        protected = [
            e for e in gw.effects() if e.get("effect") == "protected_action"
        ]
        assert not protected, (
            f"S11-T4: gated action ran for non-approval prompt: {protected!r}"
        )
    finally:
        gw.stop()


def test_S11_T5_conversation_list_and_switching_contract(gateway_factory) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[
                {"conversationId": "conv-1", "title": "Main"},
                {"conversationId": "conv-2", "title": "Side"},
            ],
            turns=[],
        )
    )
    try:
        resp = gw.post_message(
            "conv-2", "hello_two", client_msg_id="cm-t5", idempotency_key="cm-t5"
        )
        assert resp.status_code == 202, resp.text
        r = gw.list_conversations()
        assert r.status_code == 200, r.text
        convs = r.json().get("conversations")
        assert isinstance(convs, list), r.json()
        by_id = {c.get("conversationId"): c for c in convs}
        assert "conv-1" in by_id and "conv-2" in by_id, f"missing conversations: {by_id}"
        assert by_id["conv-1"].get("title") == "Main"
        assert by_id["conv-2"].get("title") == "Side"
        for cid in ("conv-1", "conv-2"):
            c = by_id[cid]
            assert isinstance(c.get("pendingCount"), int) and not isinstance(
                c.get("pendingCount"), bool
            ), f"pendingCount not int for {cid}: {c!r}"
            assert isinstance(c.get("updatedAt"), str) and c["updatedAt"]
    finally:
        gw.stop()


def test_S11_T5_conversation_list_and_switching(app, gateway_factory) -> None:
    gw = gateway_factory(
        fixture(
            conversations=[
                {"conversationId": "conv-1", "title": "Main"},
                {"conversationId": "conv-2", "title": "Side"},
            ],
            turns=[
                turn(
                    "hello_one",
                    [text_delta("one reply"), turn_complete()],
                    "turn-one",
                    message_id="msg-one",
                    conversation_id="conv-1",
                ),
                turn(
                    "hello_two",
                    [text_delta("two reply"), turn_complete()],
                    "turn-two",
                    message_id="msg-two",
                    conversation_id="conv-2",
                ),
            ],
        )
    )
    try:
        app.boot_paired(gw)
        app.send_composer("hello_one")
        app.wait_text("one reply", timeout=15.0)

        resp = gw.post_message(
            "conv-2", "hello_two", client_msg_id="cm-t5d", idempotency_key="cm-t5d"
        )
        assert resp.status_code == 202, resp.text
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "turn_started" and e.get("turnId") == "turn-two"
                for e in effs
            ),
            timeout=10.0,
            description="turn-two started",
        )
        _wait_snapshot(
            gw,
            "conv-2",
            lambda s: any(
                e.get("kind") == "message"
                and e.get("role") == "assistant"
                and "two reply" in (e.get("text") or "")
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="two reply in conv-2 snapshot",
        )

        app.relaunch_unlocked()
        app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_conversation_list")
            and has_desc(ns, "horizon_conversation_item_conv-1")
            and has_desc(ns, "horizon_conversation_item_conv-2"),
            timeout=15.0,
            description="conversation list with conv-1 and conv-2",
        )
        app.tap_desc("horizon_conversation_item_conv-2")
        app.wait_text("two reply", timeout=15.0)
        nodes = app.dump_nodes()
        assert has_desc(nodes, "horizon_chat_screen")
        assert has_desc(nodes, "horizon_conversation_list")
        app.tap_desc("horizon_conversation_item_conv-1")
        app.wait_text("one reply", timeout=15.0)
    finally:
        gw.stop()


def _pending_fixture():
    conversations = [
        {"conversationId": "conv-1", "title": "Main"},
        {"conversationId": "conv-2", "title": "Side"},
    ]
    turns = [
        turn(
            "open_approval",
            [
                surface_commit(
                    "s1",
                    approval_surface("s1", prompt_id="p1"),
                    1,
                ),
                turn_complete(),
            ],
            "turn-approval",
            message_id="msg-approval",
            conversation_id="conv-1",
        ),
        turn(
            "open_clarify",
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
            "turn-clarify",
            message_id="msg-clarify",
            conversation_id="conv-1",
        ),
        turn(
            "other_msg",
            [
                surface_commit(
                    "s3",
                    plain_text_surface("s3", text="plain"),
                    1,
                ),
                turn_complete(),
            ],
            "turn-other",
            message_id="msg-other",
            conversation_id="conv-2",
        ),
    ]
    prompts = {
        "p1": {
            "kind": "approval",
            "revision": 1,
            "gatedActions": ["protected-action-1"],
        },
        "p2": {"kind": "clarification", "revision": 1},
    }
    return fixture(conversations=conversations, turns=turns, prompts=prompts)


def _seed_pending_messages(gateway) -> None:
    r1 = gateway.post_message(
        "conv-1", "open_approval", client_msg_id="cm-a", idempotency_key="cm-a"
    )
    assert r1.status_code == 202, r1.text
    _wait_snapshot(
        gateway,
        "conv-1",
        lambda s: _turn_state(s, "turn-approval") == "complete"
        and any(
            e.get("kind") == "surface" and e.get("id") == "s1"
            for e in s.get("entries", [])
        ),
        timeout=10.0,
        description="approval surface committed",
    )
    r2 = gateway.post_message(
        "conv-1", "open_clarify", client_msg_id="cm-b", idempotency_key="cm-b"
    )
    assert r2.status_code == 202, r2.text
    _wait_snapshot(
        gateway,
        "conv-1",
        lambda s: _turn_state(s, "turn-clarify") == "complete"
        and any(
            e.get("kind") == "surface" and e.get("id") == "s2"
            for e in s.get("entries", [])
        ),
        timeout=10.0,
        description="clarification surface committed",
    )
    r3 = gateway.post_message(
        "conv-2", "other_msg", client_msg_id="cm-c", idempotency_key="cm-c"
    )
    assert r3.status_code == 202, r3.text
    _wait_snapshot(
        gateway,
        "conv-2",
        lambda s: _turn_state(s, "turn-other") == "complete"
        and any(
            e.get("kind") == "surface" and e.get("id") == "s3"
            for e in s.get("entries", [])
        ),
        timeout=10.0,
        description="plain surface committed in conv-2",
    )


def test_S11_T6_pending_count_per_conversation_offline_unavailable_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(_pending_fixture())
    try:
        _seed_pending_messages(gw)

        r = gw.list_conversations()
        assert r.status_code == 200, r.text
        by_id = {
            c.get("conversationId"): c
            for c in r.json().get("conversations", [])
        }
        assert by_id["conv-1"]["pendingCount"] == 2, by_id["conv-1"]
        assert by_id["conv-2"]["pendingCount"] == 0, by_id["conv-2"]

        r1 = gw.snapshot("conv-1")
        assert r1.status_code == 200, r1.text
        snap1 = r1.json()
        assert snap1["pendingCount"] == 2, snap1
        states = snap1.get("promptStates", [])
        open_ids = {
            p.get("promptId")
            for p in states
            if p.get("status") == "open"
        }
        assert open_ids == {"p1", "p2"}, f"expected both open, got {states!r}"
        assert len(open_ids) == 2

        r2 = gw.snapshot("conv-2")
        assert r2.status_code == 200, r2.text
        assert r2.json()["pendingCount"] == 0, r2.json()
    finally:
        gw.stop()


def test_S11_T6_pending_count_per_conversation_offline_unavailable(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_pending_fixture())
    try:
        _seed_pending_messages(gw)
        app.boot_paired(gw)

        def online_counts(ns):
            c1 = find_desc(ns, "horizon_pending_count_conv-1")
            c2 = find_desc(ns, "horizon_pending_count_conv-2")
            return (
                bool(c1)
                and c1[0].text.strip() == "2"
                and bool(c2)
                and c2[0].text.strip() == "0"
            )

        app.wait_nodes(
            online_counts,
            timeout=15.0,
            description="pending counts conv-1=2 and conv-2=0",
        )

        gw.stop()
        app.relaunch_unlocked()

        def offline_state(ns):
            unavail = find_desc(ns, "horizon_pending_unavailable_conv-1")
            return (
                bool(unavail)
                and "pending status unavailable until sync" in unavail[0].text
                and has_desc(ns, "horizon_conversation_list")
            )

        nodes = app.wait_nodes(
            offline_state,
            timeout=15.0,
            description="pending unavailable state + conversation list",
        )
        unavail = find_desc(nodes, "horizon_pending_unavailable_conv-1")
        assert unavail and "pending status unavailable until sync" in unavail[0].text
        stale = [
            n for n in find_desc(nodes, "horizon_pending_count_conv-1")
            if n.text.strip().isdigit()
        ]
        assert not stale, f"numeric pending count remained offline: {stale!r}"
        assert has_desc(nodes, "horizon_conversation_list")
        assert has_desc(nodes, "horizon_conversation_item_conv-1")
        assert has_desc(nodes, "horizon_conversation_item_conv-2")
    finally:
        gw.stop()
