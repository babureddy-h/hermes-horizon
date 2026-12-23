"""S12 — forms: fill, validation, single atomic submit, settled read-only."""

from __future__ import annotations

import time

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    fixture,
    form_surface,
    surface_commit,
    turn,
    turn_complete,
)
from helpers.b003_ui import find_desc, has_desc, texts_joined

FORM_FIELDS = [
    {"id": "email", "label": "Email", "type": "email", "required": True},
    {"id": "name", "label": "Name", "type": "text", "required": True},
]
VALID_FIELDS = {"email": "ada@example.org", "name": "Ada"}


def _form_fixture():
    surface = form_surface(
        "s1", FORM_FIELDS, title="Details", prompt_id="p1"
    )
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "form1",
                [surface_commit("s1", surface, 1), turn_complete()],
                "turn-form1",
                message_id="msg-form1",
            )
        ],
        prompts={"p1": {"kind": "form", "revision": 1}},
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


def _prompt_posts(gateway, pid="p1"):
    needle = f"/prompts/{pid}/responses"
    return [
        r for r in gateway.requests()
        if r.get("method", "").upper() == "POST"
        and needle in (r.get("path") or "")
    ]


def _open_form_via_http(gateway):
    resp = gateway.post_message(
        "conv-1", "form1", client_msg_id="cm-form", idempotency_key="cm-form"
    )
    assert resp.status_code == 202, resp.text
    return _wait_snapshot(
        gateway,
        "conv-1",
        lambda s: any(
            p.get("promptId") == "p1" and p.get("status") == "open"
            for p in s.get("promptStates", [])
        ),
        timeout=10.0,
        description="form prompt p1 open",
    )


def _send_enabled(ns):
    nodes = find_desc(ns, "horizon_form_s1_send")
    return bool(nodes) and nodes[0].enabled


def test_S12_T1_form_fill_no_auto_submit(app, gateway_factory) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("form1")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.type_into("horizon_form_s1_field_name", "Ada")
        time.sleep(1.0)
        nodes = app.dump_nodes()
        fields = find_desc(nodes, "horizon_form_s1_field_name")
        assert fields, "name field node missing"
        assert "Ada" in fields[0].text or "Ada" in texts_joined(nodes), (
            f"S12-T1: typed value not visible in field: {fields[0]!r}"
        )
        assert has_desc(nodes, "horizon_surface_s1 open"), (
            "S12-T1: form left open state before submission"
        )
        assert not _prompt_responses(gw), (
            f"S12-T1: prompt_response fired on fill only: {_prompt_responses(gw)!r}"
        )
        assert not _prompt_posts(gw), (
            f"S12-T1: response POST sent on fill only: {_prompt_posts(gw)!r}"
        )
        send = find_desc(nodes, "horizon_form_s1_send")
        assert send, "send node missing"
        assert send[0].enabled is False, (
            "S12-T1: Send must stay disabled while required email is missing"
        )
    finally:
        gw.stop()


def test_S12_T2_invalid_field_validation_send_disabled_no_request(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("form1")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.type_into("horizon_form_s1_field_email", "not-an-email")
        app.type_into("horizon_form_s1_field_name", "Ada")

        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_form_s1_error_email"))
            and bool(find_desc(ns, "horizon_form_s1_error_email")[0].text.strip()),
            timeout=10.0,
            description="inline email validation error",
        )
        send = find_desc(nodes, "horizon_form_s1_send")
        assert send, "send node missing"
        assert send[0].enabled is False, (
            "S12-T2: Send must be disabled for invalid email"
        )
        cx, cy = send[0].center
        app.device.shell(f"input tap {cx} {cy}", timeout=15)
        time.sleep(1.0)
        assert not _prompt_responses(gw), (
            "S12-T2: invalid form still produced prompt_response"
        )
        assert not _prompt_posts(gw), (
            "S12-T2: invalid form still POSTed /prompts/p1/responses"
        )

        app.clear_and_type("horizon_form_s1_field_email", "ada@example.org")
        app.wait_desc_gone("horizon_form_s1_error_email", timeout=10.0)
        nodes = app.wait_nodes(
            _send_enabled, timeout=10.0, description="Send enabled after valid email"
        )
        assert _send_enabled(nodes)
    finally:
        gw.stop()


def test_S12_T2_invalid_field_validation_send_disabled_no_request_contract(
    gateway_factory,
) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        _open_form_via_http(gw)

        missing = {
            "clientMsgId": "bad-missing",
            "promptRevision": 1,
            "answer": {"kind": "form", "fields": {"name": "Ada"}},
        }
        r = gw.post_prompt_response(
            "conv-1", "p1", missing, idem_key="bad-missing"
        )
        assert r.status_code in (400, 422), r.text
        detail = r.json().get("detail") or {}
        assert detail.get("code") == "invalid_answer", r.text
        field_errors = detail.get("fieldErrors") or {}
        assert "email" in field_errors and str(field_errors["email"]).strip(), (
            f"S12-T2 contract: missing-email errors lacked email key: {detail}"
        )
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 1, snap
        p1 = next(
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        )
        assert p1.get("status") == "open" and p1.get("settlement") is None
        assert not _prompt_responses(gw)

        bad_email = {
            "clientMsgId": "bad-email",
            "promptRevision": 1,
            "answer": {
                "kind": "form",
                "fields": {"name": "Ada", "email": "not-an-email"},
            },
        }
        r2 = gw.post_prompt_response(
            "conv-1", "p1", bad_email, idem_key="bad-email"
        )
        assert r2.status_code in (400, 422), r2.text
        detail2 = r2.json().get("detail") or {}
        assert detail2.get("code") == "invalid_answer", r2.text
        ferr2 = detail2.get("fieldErrors") or {}
        assert "email" in ferr2 and str(ferr2["email"]).strip(), detail2
        time.sleep(0.3)
        snap2 = gw.snapshot("conv-1").json()
        assert snap2["pendingCount"] == 1, snap2
        p1b = next(
            p for p in snap2["promptStates"] if p.get("promptId") == "p1"
        )
        assert p1b.get("status") == "open"
        assert not _prompt_responses(gw), (
            f"S12-T2 contract: invalid answers produced effects: {gw.effects()!r}"
        )
    finally:
        gw.stop()


def test_S12_T3_valid_form_single_atomic_post(app, gateway_factory) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("form1")
        app.wait_desc("horizon_surface_s1 open", timeout=15.0)
        app.type_into("horizon_form_s1_field_email", "ada@example.org")
        app.type_into("horizon_form_s1_field_name", "Ada")
        app.wait_nodes(
            _send_enabled, timeout=10.0, description="Send enabled for valid form"
        )
        send = app.node_desc("horizon_form_s1_send")
        cx, cy = send.center
        app.device.shell(f"input tap {cx} {cy}", timeout=15)
        app.device.shell(f"input tap {cx} {cy}", timeout=15)

        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="form prompt_response p1",
        )
        time.sleep(0.5)
        responses = _prompt_responses(gw, "p1")
        assert len(responses) == 1, (
            f"S12-T3: expected exactly 1 prompt_response, got {responses!r}"
        )
        answer = responses[0].get("answer") or {}
        assert answer.get("kind") == "form", answer
        assert answer.get("fields") == VALID_FIELDS, answer

        posts = _prompt_posts(gw, "p1")
        assert 1 <= len(posts) <= 2, f"S12-T3: unexpected POST count: {posts!r}"
        ok_posts = [p for p in posts if p.get("status") == 200]
        assert 1 <= len(ok_posts) <= 2, f"S12-T3: unexpected 200 count: {posts!r}"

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
        p1_states = [
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        ]
        assert len(p1_states) == 1, p1_states
        assert p1_states[0]["status"] == "settled"
        settlement_answer = (p1_states[0].get("settlement") or {}).get("answer") or {}
        assert settlement_answer.get("fields") == VALID_FIELDS, settlement_answer
        assert snap["pendingCount"] == 0, snap
        entry = next(
            e for e in snap["entries"]
            if e.get("kind") == "surface" and e.get("id") == "s1"
        )
        assert entry["status"] == "settled", entry
    finally:
        gw.stop()


def test_S12_T3_valid_form_single_atomic_post_contract(gateway_factory) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        _open_form_via_http(gw)

        stale = {
            "clientMsgId": "stale-1",
            "promptRevision": 99,
            "answer": {"kind": "form", "fields": VALID_FIELDS},
        }
        r_stale = gw.post_prompt_response("conv-1", "p1", stale, idem_key="stale-1")
        assert r_stale.status_code == 409, r_stale.text
        assert r_stale.json()["detail"]["code"] == "stale_revision", r_stale.text
        time.sleep(0.3)
        assert not _prompt_responses(gw), "stale revision triggered an effect"
        snap = gw.snapshot("conv-1").json()
        assert snap["pendingCount"] == 1, snap

        body = {
            "clientMsgId": "ok-1",
            "promptRevision": 1,
            "answer": {"kind": "form", "fields": VALID_FIELDS},
        }
        r1 = gw.post_prompt_response("conv-1", "p1", body, idem_key="ok-1")
        assert r1.status_code == 200, r1.text
        j1 = r1.json()
        assert j1.get("promptId") == "p1"
        assert j1.get("promptRevision") == 1
        assert j1.get("status") == "settled"
        settlement = j1.get("settlement") or {}
        assert (settlement.get("answer") or {}).get("fields") == VALID_FIELDS
        assert isinstance(settlement.get("settledAt"), str) and settlement["settledAt"]

        _wait_effects(
            gw,
            lambda effs: any(
                e.get("effect") == "prompt_response" and e.get("promptId") == "p1"
                for e in effs
            ),
            timeout=10.0,
            description="prompt_response p1",
        )

        r2 = gw.post_prompt_response("conv-1", "p1", body, idem_key="ok-1")
        assert r2.status_code == 200, r2.text
        assert r2.json() == j1, (
            f"S12-T3 contract: idempotent replay changed body: {r2.json()} vs {j1}"
        )
        time.sleep(0.3)
        assert len(_prompt_responses(gw, "p1")) == 1, (
            f"S12-T3 contract: duplicate effect: {gw.effects()!r}"
        )

        diff = {
            "clientMsgId": "ok-1",
            "promptRevision": 1,
            "answer": {
                "kind": "form",
                "fields": {"email": "grace@example.org", "name": "Grace"},
            },
        }
        r3 = gw.post_prompt_response("conv-1", "p1", diff, idem_key="ok-1")
        assert r3.status_code == 409, r3.text
        assert r3.json()["detail"]["code"] == "idempotency_conflict", r3.text

        after = {
            "clientMsgId": "after-1",
            "promptRevision": 1,
            "answer": {"kind": "form", "fields": VALID_FIELDS},
        }
        r4 = gw.post_prompt_response("conv-1", "p1", after, idem_key="after-1")
        assert r4.status_code == 409, r4.text
        assert r4.json()["detail"]["code"] == "settled", r4.text
    finally:
        gw.stop()


def _submit_valid_form_via_ui(app, gw) -> None:
    app.boot_paired(gw)
    app.send_composer("form1")
    app.wait_desc("horizon_surface_s1 open", timeout=15.0)
    app.type_into("horizon_form_s1_field_email", "ada@example.org")
    app.type_into("horizon_form_s1_field_name", "Ada")
    app.wait_nodes(
        _send_enabled, timeout=10.0, description="Send enabled for valid form"
    )
    app.tap_desc("horizon_form_s1_send")
    app.wait_desc("horizon_surface_s1 settled", timeout=15.0)


def test_S12_T4_settled_form_read_only(app, gateway_factory) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        _submit_valid_form_via_ui(app, gw)
        nodes = app.wait_nodes(
            lambda ns: "Ada" in texts_joined(ns)
            and "ada@example.org" in texts_joined(ns),
            timeout=10.0,
            description="settled form values visible",
        )
        assert has_desc(nodes, "horizon_surface_s1 settled")
        assert "Ada" in texts_joined(nodes)
        assert "ada@example.org" in texts_joined(nodes)
        assert not find_desc(nodes, "horizon_form_s1_field_"), (
            "S12-T4: editable field nodes remained after settlement"
        )
        assert not has_desc(nodes, "horizon_form_s1_send"), (
            "S12-T4: send control remained after settlement"
        )

        card = find_desc(nodes, "horizon_surface_s1 settled")[0]
        cx, cy = card.center
        app.device.shell(f"input tap {cx} {cy}", timeout=15)
        time.sleep(0.5)
        after = app.dump_nodes()
        assert has_desc(after, "horizon_surface_s1 settled")
        assert not find_desc(after, "horizon_form_s1_field_"), (
            "S12-T4: tapping settled card re-opened editing"
        )
        assert not has_desc(after, "horizon_form_s1_send")
        assert "Ada" in texts_joined(after)
        assert "ada@example.org" in texts_joined(after)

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
        entry = next(
            e for e in snap["entries"]
            if e.get("kind") == "surface" and e.get("id") == "s1"
        )
        assert entry["status"] == "settled", entry
        answer = (entry.get("settlement") or {}).get("answer") or {}
        assert answer.get("fields") == VALID_FIELDS, entry
        assert snap["pendingCount"] == 0, snap
    finally:
        gw.stop()


def test_S12_T5_settled_form_read_only_after_restart(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_form_fixture())
    try:
        _submit_valid_form_via_ui(app, gw)
        app.relaunch_unlocked()
        app.wait_desc("horizon_surface_s1 settled", timeout=15.0)
        nodes = app.wait_nodes(
            lambda ns: "Ada" in texts_joined(ns)
            and "ada@example.org" in texts_joined(ns),
            timeout=10.0,
            description="settled values visible after restart",
        )
        assert has_desc(nodes, "horizon_surface_s1 settled")
        assert "Ada" in texts_joined(nodes)
        assert "ada@example.org" in texts_joined(nodes)
        assert not find_desc(nodes, "horizon_form_s1_field_")
        assert not has_desc(nodes, "horizon_form_s1_send")

        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: any(
                p.get("promptId") == "p1" and p.get("status") == "settled"
                for p in s.get("promptStates", [])
            )
            and any(
                e.get("kind") == "surface"
                and e.get("id") == "s1"
                and e.get("status") == "settled"
                for e in s.get("entries", [])
            ),
            timeout=10.0,
            description="p1 + s1 settled after restart",
        )
        p1 = next(
            p for p in snap["promptStates"] if p.get("promptId") == "p1"
        )
        assert p1["status"] == "settled", p1
        assert p1.get("settlement") is not None
        assert snap["pendingCount"] == 0, snap
    finally:
        gw.stop()
