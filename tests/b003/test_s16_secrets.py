"""S16 — one-use secret challenges (live-only, masked, never persisted)."""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from helpers.adb_utils import HarnessError
from helpers.b003_fixtures import (
    fixture,
    secret_prompt,
    text_delta,
    turn,
    turn_complete,
)
from helpers.b003_gateway import collect_sse
from helpers.b003_ui import (
    app_alive,
    find_desc,
    has_desc,
    logcat_dump,
    root_scan,
    texts_joined,
)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def _secret_received(gateway, pid=None):
    out = [
        e for e in gateway.effects() if e.get("effect") == "secret_received"
    ]
    if pid is None:
        return out
    return [e for e in out if e.get("promptId") == pid]


def _turn_state(snapshot, turn_id):
    for item in snapshot.get("activeTurns", []):
        if item.get("turnId") == turn_id:
            return item.get("state")
    return None


def _post_secret(gateway, cid, pid, body, headers=None):
    with gateway.client() as client:
        return client.post(
            f"/v1/conversations/{cid}/secret-prompts/{pid}/response",
            json=body,
            headers=headers or {},
        )


def _delete_secret(gateway, cid, pid):
    with gateway.client() as client:
        return client.delete(
            f"/v1/conversations/{cid}/secret-prompts/{pid}"
        )


def _host_leak_paths(gateway, needle: str) -> list:
    needle_b = needle.encode("utf-8")
    hits = []
    state_dir = Path(gateway.state_dir)
    if state_dir.exists():
        for path in sorted(state_dir.rglob("*")):
            if path.is_file():
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                if needle_b in data:
                    hits.append(str(path))
    for path in (
        Path(gateway.effects_path),
        Path(gateway.requests_path),
        Path(gateway.log_path),
    ):
        if path.is_file():
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if needle_b in data:
                hits.append(str(path))
    return hits


def _requests_matching(gateway, method, needle, status=None):
    out = []
    for rec in gateway.requests():
        if rec.get("method", "").upper() != method.upper():
            continue
        if needle not in (rec.get("path") or ""):
            continue
        if status is not None and rec.get("status") != status:
            continue
        out.append(rec)
    return out


def _secret_turn_fixture():
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "secret_open",
                [
                    secret_prompt(
                        "sp1",
                        "ss1",
                        title="Enter API key",
                        description="Used once, never stored",
                    ),
                    turn_complete(),
                ],
                "turn-secret1",
                message_id="msg-secret1",
            )
        ],
        prompts={"sp1": {"kind": "secret", "revision": 1}},
    )


def test_S16_T1_secret_card_masked_input_no_plaintext(
    app, gateway_factory
) -> None:
    canary = "CANARY_SECRET_9f3a1b"
    gw = gateway_factory(_secret_turn_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("secret_open")
        app.wait_desc("horizon_secret_ss1_field", timeout=15.0)
        submit = find_desc(app.dump_nodes(), "horizon_secret_ss1_submit")
        dismiss = find_desc(app.dump_nodes(), "horizon_secret_ss1_dismiss")
        assert submit and submit[0].clickable is True, submit
        assert dismiss and dismiss[0].clickable is True, dismiss

        app.type_into("horizon_secret_ss1_field", canary)
        xml_text = app.device.dump_xml()
        nodes = app.dump_nodes()
        assert canary not in xml_text, (
            "S16-T1: canary plaintext appeared in UI dump"
        )
        for node in nodes:
            assert canary not in node.searchable, (
                f"S16-T1: canary plaintext in node: {node!r}"
            )
        field = find_desc(nodes, "horizon_secret_ss1_field")
        assert field, "S16-T1: secret field missing after typing"
        masked = field[0].text.strip()
        assert masked, f"S16-T1: masked field text empty: {field[0]!r}"
        assert masked != canary and canary not in masked, (
            f"S16-T1: field text not masked: {masked!r}"
        )
        assert find_desc(nodes, "horizon_secret_ss1_submit"), "submit missing"
        assert (
            find_desc(nodes, "horizon_secret_ss1_submit")[0].clickable is True
        )
        assert find_desc(nodes, "horizon_secret_ss1_dismiss"), "dismiss missing"
        assert (
            find_desc(nodes, "horizon_secret_ss1_dismiss")[0].clickable is True
        )

        snap = gw.snapshot("conv-1").json()
        assert snap.get("pendingCount", 0) == 0, snap
        assert not any(
            p.get("promptId") == "sp1"
            for p in snap.get("promptStates", [])
        ), f"S16-T1: secret prompt appeared in promptStates: {snap}"
        assert not any(
            e.get("id") == "sp1"
            or (e.get("surface") or {}).get("surfaceId") == "sp1"
            for e in snap.get("entries", [])
        ), f"S16-T1: secret prompt appeared in entries: {snap}"
        assert "sp1" not in json.dumps(snap), (
            f"S16-T1: secret prompt id leaked in snapshot: {snap}"
        )
    finally:
        gw.stop()


def test_S16_T2_secret_submit_once_over_https_clears_ui(
    app, gateway_factory
) -> None:
    canary = "CANARY_SECRET_subm2c"
    gw = gateway_factory(_secret_turn_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("secret_open")
        app.wait_desc("horizon_secret_ss1_field", timeout=15.0)
        app.type_into("horizon_secret_ss1_field", canary)

        pre_xml = app.device.dump_xml()
        pre_nodes = app.dump_nodes()
        assert canary not in pre_xml, (
            "S16-T2: canary plaintext appeared in pre-clear dump"
        )
        pre_field = find_desc(pre_nodes, "horizon_secret_ss1_field")
        assert pre_field, "S16-T2: secret field missing before submit"
        pre_masked = pre_field[0].text.strip()
        assert pre_masked and canary not in pre_masked, (
            f"S16-T2: pre-clear field not masked: {pre_masked!r}"
        )

        app.tap_desc("horizon_secret_ss1_submit")
        _wait_effects(
            gw,
            lambda effs: len(
                [
                    e for e in effs
                    if e.get("effect") == "secret_received"
                    and e.get("promptId") == "sp1"
                ]
            ) == 1,
            timeout=10.0,
            description="secret_received sp1",
        )
        received = _secret_received(gw, "sp1")
        assert len(received) == 1, received
        assert received[0].get("sha256") == sha256_hex(canary), received[0]
        assert len(_secret_received(gw)) == 1, gw.effects()

        app.wait_desc_gone("horizon_secret_ss1_field", timeout=15.0)
        nodes = app.dump_nodes()
        xml_text = app.device.dump_xml()
        assert canary not in xml_text, (
            "S16-T2: canary plaintext remained in UI dump after submit"
        )
        for node in nodes:
            assert canary not in node.searchable, (
                f"S16-T2: canary plaintext in node after submit: {node!r}"
            )
        assert not find_desc(nodes, "horizon_secret_ss1_field"), (
            "S16-T2: secret field remained after submit"
        )
        editable_surface = [
            n for n in find_desc(nodes, "horizon_surface_ss1")
            if "edit" in n.cls.lower() or n.desc.endswith("_field")
        ]
        assert not editable_surface, (
            f"S16-T2: editable secret surface remained: {editable_surface!r}"
        )

        snap = gw.snapshot("conv-1").json()
        snap_text = json.dumps(snap)
        assert canary not in snap_text, (
            "S16-T2: canary plaintext appeared in snapshot JSON"
        )
        assert not any(
            p.get("promptId") == "sp1"
            for p in snap.get("promptStates", [])
        ), f"S16-T2: sp1 promptState present: {snap}"
        assert not any(
            e.get("id") == "sp1"
            or (e.get("surface") or {}).get("surfaceId") == "sp1"
            for e in snap.get("entries", [])
        ), f"S16-T2: sp1 entry present: {snap}"

        leaks = _host_leak_paths(gw, canary)
        assert not leaks, (
            f"S16-T2: canary plaintext found in host files: {leaks}"
        )
        req_posts = _requests_matching(
            gw, "POST", "/secret-prompts/sp1/response", status=200
        )
        assert req_posts, (
            f"S16-T2: missing POST /secret-prompts/sp1/response 200: "
            f"{gw.requests()!r}"
        )
        assert canary not in json.dumps(gw.requests()), (
            "S16-T2: canary leaked into request log"
        )
        assert canary not in Path(gw.requests_path).read_text(
            encoding="utf-8", errors="replace"
        )
        msg_posts = _requests_matching(gw, "POST", "/messages")
        for req in msg_posts:
            assert canary not in (req.get("path") or ""), req
        no_prompt_effect = [
            e for e in gw.effects()
            if e.get("effect") == "prompt_response"
            and e.get("promptId") == "sp1"
        ]
        assert not no_prompt_effect, (
            f"S16-T2: prompt_response effect emitted for secret: "
            f"{no_prompt_effect!r}"
        )
    finally:
        gw.stop()


def test_S16_T2_secret_submit_once_over_https_clears_ui_contract(
    gateway_factory,
) -> None:
    canary = "CANARY_SECRET_subm2c"
    turns = [
        turn(
            "secret_open",
            [
                text_delta("requested "),
                secret_prompt("sp1", "ss1"),
                turn_complete(),
            ],
            "turn-secret1",
            message_id="msg-secret1",
        ),
        turn(
            "secret_open2",
            [
                text_delta("second "),
                secret_prompt("sp2", "ss2"),
                turn_complete(),
            ],
            "turn-secret2",
            message_id="msg-secret2",
        ),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=turns,
            prompts={
                "sp1": {"kind": "secret", "revision": 1},
                "sp2": {"kind": "secret", "revision": 1},
            },
        )
    )
    try:
        r1 = gw.post_message(
            "conv-1",
            "secret_open",
            client_msg_id="cm-sp1",
            idempotency_key="cm-sp1",
        )
        assert r1.status_code == 202, r1.text
        snap = _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-secret1") == "complete",
            timeout=10.0,
            description="turn-secret1 complete",
        )
        assert snap.get("pendingCount", 0) == 0, snap
        assert not any(
            p.get("promptId") == "sp1"
            for p in snap.get("promptStates", [])
        ), snap
        watermark = snap.get("eventWatermark")
        assert watermark, f"S16-T2 contract: snapshot watermark missing: {snap}"

        replay = collect_sse(
            gw, "conv-1", after="", stop_types={"turn_complete"}, timeout=5.0
        )
        replay_types = [
            r["data"].get("type")
            for r in replay
            if isinstance(r.get("data"), dict)
        ]
        assert "text_delta" in replay_types, replay_types
        assert "turn_complete" in replay_types, replay_types
        assert "secret_prompt" not in replay_types, (
            f"S16-T2 contract: secret_prompt was journaled: {replay_types}"
        )

        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(
                collect_sse,
                gw,
                "conv-1",
                watermark,
                {"secret_prompt"},
                5.0,
            )
            time.sleep(0.5)
            r2 = gw.post_message(
                "conv-1",
                "secret_open2",
                client_msg_id="cm-sp2",
                idempotency_key="cm-sp2",
            )
            assert r2.status_code == 202, r2.text
            live = fut.result(timeout=10)

        live_secrets = [
            rec for rec in live
            if isinstance(rec.get("data"), dict)
            and rec["data"].get("type") == "secret_prompt"
        ]
        assert live_secrets, f"S16-T2 contract: no live secret_prompt: {live!r}"
        assert live_secrets[0].get("id") is None, (
            f"S16-T2 contract: live secret_prompt carried id: {live_secrets[0]!r}"
        )
        payload = live_secrets[0]["data"].get("payload") or {}
        assert payload.get("promptId") == "sp2", payload
        assert payload.get("surfaceId") == "ss2", payload
        assert payload.get("title"), payload
        assert payload.get("description"), payload

        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-secret2") == "complete",
            timeout=10.0,
            description="turn-secret2 complete",
        )
        later = collect_sse(
            gw, "conv-1", after=watermark, stop_types={"turn_complete"}, timeout=5.0
        )
        later_types = [
            r["data"].get("type")
            for r in later
            if isinstance(r.get("data"), dict)
        ]
        assert "text_delta" in later_types, later_types
        assert "turn_complete" in later_types, later_types
        assert "secret_prompt" not in later_types, (
            f"S16-T2 contract: live secret_prompt replayed: {later_types}"
        )
        r_resp = _post_secret(
            gw, "conv-1", "sp1", {"clientMsgId": "s1", "value": canary}
        )
        assert r_resp.status_code == 200, r_resp.text
        r_body = r_resp.json()
        assert r_body.get("promptId") == "sp1", r_body
        assert r_body.get("status") == "accepted", r_body
        assert canary not in r_resp.text, (
            "S16-T2 contract: secret value echoed in response body"
        )
        _wait_effects(
            gw,
            lambda effs: len(
                [
                    e for e in effs
                    if e.get("effect") == "secret_received"
                    and e.get("promptId") == "sp1"
                ]
            ) == 1,
            timeout=10.0,
            description="secret_received sp1",
        )
        received = _secret_received(gw, "sp1")
        assert len(received) == 1, received
        assert received[0].get("sha256") == sha256_hex(canary), received[0]
        assert canary not in json.dumps(received), received

        for dup_body in (
            {"clientMsgId": "s1", "value": canary},
            {"clientMsgId": "s2", "value": "CANARY_SECRET_other2c"},
        ):
            r_dup = _post_secret(gw, "conv-1", "sp1", dup_body)
            assert r_dup.status_code in (409, 410), r_dup.text
            detail = r_dup.json().get("detail") or {}
            assert detail.get("code") == "challenge_unavailable", r_dup.text
        time.sleep(0.2)
        assert len(_secret_received(gw, "sp1")) == 1, gw.effects()

        snap = gw.snapshot("conv-1").json()
        assert canary not in json.dumps(snap), (
            "S16-T2 contract: canary in snapshot"
        )
        assert not any(
            p.get("promptId") == "sp1"
            for p in snap.get("promptStates", [])
        ), snap
        assert not any(
            e.get("id") == "sp1"
            or (e.get("surface") or {}).get("surfaceId") == "sp1"
            for e in snap.get("entries", [])
        ), snap
        leaks = _host_leak_paths(gw, canary)
        assert not leaks, f"S16-T2 contract: canary leaked in host files: {leaks}"

        full_replay = collect_sse(
            gw, "conv-1", after="", stop_types={"turn_complete"}, timeout=5.0
        )
        forbidden = [
            rec for rec in full_replay
            if isinstance(rec.get("data"), dict)
            and rec["data"].get("type")
            in ("secret_prompt", "secret_prompt_closed")
        ]
        assert not forbidden, (
            f"S16-T2 contract: live secret events journaled: {forbidden!r}"
        )
        gw_ttl = gateway_factory(
            fixture(
                conversations=[{"conversationId": "conv-1", "title": "Main"}],
                turns=[
                    turn(
                        "secret_ttl",
                        [
                            secret_prompt("spt", "sst"),
                            turn_complete(),
                        ],
                        "turn-ttl",
                        message_id="msg-ttl",
                    )
                ],
                prompts={"spt": {"kind": "secret", "revision": 1}},
            ),
            env_overrides={"HORIZON_SECRET_TTL_SECONDS": "1"},
        )
        try:
            r_t = gw_ttl.post_message(
                "conv-1",
                "secret_ttl",
                client_msg_id="cm-ttl",
                idempotency_key="cm-ttl",
            )
            assert r_t.status_code == 202, r_t.text
            _wait_snapshot(
                gw_ttl,
                "conv-1",
                lambda s: _turn_state(s, "turn-ttl") == "complete",
                timeout=10.0,
                description="turn-ttl complete",
            )
            canary_ttl = "CANARY_SECRET_ttl2a"
            time.sleep(1.5)
            r_late = _post_secret(
                gw_ttl,
                "conv-1",
                "spt",
                {"clientMsgId": "t1", "value": canary_ttl},
            )
            assert r_late.status_code in (409, 410), r_late.text
            detail_t = r_late.json().get("detail") or {}
            assert detail_t.get("code") == "challenge_unavailable", r_late.text
            assert canary_ttl not in r_late.text
            time.sleep(0.2)
            assert not _secret_received(gw_ttl), gw_ttl.effects()
            assert not _host_leak_paths(gw_ttl, canary_ttl)
        finally:
            gw_ttl.stop()
    finally:
        gw.stop()


def _two_secret_fixture():
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "secret_open",
                [secret_prompt("sp1", "ss1"), turn_complete()],
                "turn-secret-a",
                message_id="msg-secret-a",
            ),
            turn(
                "secret_open_b",
                [secret_prompt("sp2", "ss2"), turn_complete()],
                "turn-secret-b",
                message_id="msg-secret-b",
            ),
        ],
        prompts={
            "sp1": {"kind": "secret", "revision": 1},
            "sp2": {"kind": "secret", "revision": 1},
        },
    )


def test_S16_T3_no_secret_plaintext_logcat_datadir_state(
    app, gateway_factory
) -> None:
    canary1 = "CANARY_SECRET_9f3a1b"
    canary2 = "CANARY_SECRET_cancel2"
    gw = gateway_factory(_two_secret_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("secret_open")
        app.wait_desc("horizon_secret_ss1_field", timeout=15.0)
        app.type_into("horizon_secret_ss1_field", canary1)
        pre_xml = app.device.dump_xml()
        assert canary1 not in pre_xml, (
            "S16-T3: canary1 plaintext in UI dump before submit"
        )
        pre_nodes = app.dump_nodes()
        pre_field = find_desc(pre_nodes, "horizon_secret_ss1_field")
        assert pre_field and pre_field[0].text.strip(), pre_field
        assert canary1 not in pre_field[0].text, pre_field[0]
        app.tap_desc("horizon_secret_ss1_submit")
        _wait_effects(
            gw,
            lambda effs: len(
                [
                    e for e in effs
                    if e.get("effect") == "secret_received"
                    and e.get("promptId") == "sp1"
                ]
            ) == 1,
            timeout=10.0,
            description="secret_received sp1",
        )
        rec1 = _secret_received(gw, "sp1")
        assert len(rec1) == 1 and rec1[0].get("sha256") == sha256_hex(canary1), rec1
        app.wait_desc_gone("horizon_secret_ss1_field", timeout=15.0)

        app.send_composer("secret_open_b")
        app.wait_desc("horizon_secret_ss2_field", timeout=15.0)
        app.type_into("horizon_secret_ss2_field", canary2)
        pre2_xml = app.device.dump_xml()
        assert canary2 not in pre2_xml, (
            "S16-T3: canary2 plaintext in UI dump before dismiss"
        )
        app.tap_desc("horizon_secret_ss2_dismiss")
        gw.wait_for(
            lambda: any(
                r.get("status") in (200, 204)
                for r in _requests_matching(
                    gw, "DELETE", "/secret-prompts/sp2"
                )
            ),
            timeout=10.0,
            description="DELETE /secret-prompts/sp2 200/204",
        )
        app.wait_desc_gone("horizon_secret_ss2_field", timeout=15.0)
        time.sleep(0.2)
        assert not _secret_received(gw, "sp2"), gw.effects()
        logcat = logcat_dump(app.device)
        assert canary1 not in logcat, "S16-T3: canary1 plaintext in logcat"
        assert canary2 not in logcat, "S16-T3: canary2 plaintext in logcat"
        hits1 = root_scan(app.device, canary1)
        hits2 = root_scan(app.device, canary2)
        assert not hits1, f"S16-T3: canary1 found in app data: {hits1}"
        assert not hits2, f"S16-T3: canary2 found in app data: {hits2}"
        for canary in (canary1, canary2):
            leaks = _host_leak_paths(gw, canary)
            assert not leaks, (
                f"S16-T3: {canary} leaked in host state/log files: {leaks}"
            )
        for path in (gw.effects_path, gw.requests_path, gw.log_path):
            text = Path(path).read_text(encoding="utf-8", errors="replace")
            assert canary1 not in text, (
                f"S16-T3: canary1 in {path}"
            )
            assert canary2 not in text, (
                f"S16-T3: canary2 in {path}"
            )
        assert app_alive(app.device), "S16-T3: app process not alive"
        nodes = app.dump_nodes()
        assert has_desc(nodes, "horizon_chat_screen"), (
            "S16-T3: horizon_chat_screen missing after scans"
        )
    finally:
        gw.stop()


def test_S16_T4_dismiss_or_kill_drops_never_queued(
    app, gateway_factory
) -> None:
    canary_dismiss = "CANARY_SECRET_dism4"
    canary_kill = "CANARY_SECRET_kill5"
    gw = gateway_factory(_two_secret_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("secret_open")
        app.wait_desc("horizon_secret_ss1_field", timeout=15.0)
        app.type_into("horizon_secret_ss1_field", canary_dismiss)
        app.tap_desc("horizon_secret_ss1_dismiss")
        gw.wait_for(
            lambda: any(
                r.get("status") in (200, 204)
                for r in _requests_matching(
                    gw,
                    "DELETE",
                    "/v1/conversations/conv-1/secret-prompts/sp1",
                )
            ),
            timeout=10.0,
            description="DELETE /v1/conversations/conv-1/secret-prompts/sp1",
        )
        app.wait_desc_gone("horizon_secret_ss1_field", timeout=15.0)
        time.sleep(0.2)
        assert not _secret_received(gw, "sp1"), gw.effects()
        r_late = _post_secret(
            gw, "conv-1", "sp1", {"clientMsgId": "d1", "value": canary_dismiss}
        )
        assert r_late.status_code in (409, 410), r_late.text
        assert (
            (r_late.json().get("detail") or {}).get("code")
            == "challenge_unavailable"
        ), r_late.text
        snap = gw.snapshot("conv-1").json()
        assert "sp1" not in json.dumps(snap), (
            f"S16-T4: sp1 leaked into snapshot: {snap}"
        )
        assert canary_dismiss not in json.dumps(snap), (
            "S16-T4: canary_dismiss in snapshot"
        )
        assert canary_dismiss not in logcat_dump(app.device), (
            "S16-T4: canary_dismiss in logcat"
        )
        assert not root_scan(app.device, canary_dismiss), (
            "S16-T4: canary_dismiss found in app data"
        )
        assert not _host_leak_paths(gw, canary_dismiss), (
            "S16-T4: canary_dismiss leaked in host files"
        )
        assert canary_dismiss not in json.dumps(gw.requests()), (
            "S16-T4: canary_dismiss in request log"
        )
        for req in _requests_matching(gw, "POST", "/messages"):
            assert canary_dismiss not in (req.get("path") or ""), req
        app.send_composer("secret_open_b")
        app.wait_desc("horizon_secret_ss2_field", timeout=15.0)
        app.type_into("horizon_secret_ss2_field", canary_kill)
        app.device.force_stop()
        app.relaunch_unlocked()
        app.wait_desc_gone("horizon_secret_ss2_field", timeout=10.0)
        nodes = app.dump_nodes()
        assert not find_desc(nodes, "horizon_secret_ss2_field"), (
            "S16-T4: secret field for sp2 remained after kill/relaunch"
        )
        time.sleep(0.5)
        r_kill = _post_secret(
            gw, "conv-1", "sp2", {"clientMsgId": "k1", "value": canary_kill}
        )
        assert r_kill.status_code in (409, 410), r_kill.text
        assert (
            (r_kill.json().get("detail") or {}).get("code")
            == "challenge_unavailable"
        ), r_kill.text
        time.sleep(0.2)
        assert not _secret_received(gw), gw.effects()
        snap = gw.snapshot("conv-1").json()
        assert "sp2" not in json.dumps(snap), (
            f"S16-T4: sp2 leaked into snapshot: {snap}"
        )
        assert canary_kill not in json.dumps(snap), (
            "S16-T4: canary_kill in snapshot"
        )
        assert canary_kill not in logcat_dump(app.device), (
            "S16-T4: canary_kill in logcat"
        )
        assert not root_scan(app.device, canary_kill), (
            "S16-T4: canary_kill found in app data"
        )
        assert not _host_leak_paths(gw, canary_kill), (
            "S16-T4: canary_kill leaked in host files"
        )
    finally:
        gw.stop()


def test_S16_T4_dismiss_or_kill_drops_never_queued_contract(
    gateway_factory,
) -> None:
    canary = "CANARY_SECRET_ctr4c"
    turns = [
        turn(
            "secret_d",
            [secret_prompt("spd", "ssd"), turn_complete()],
            "turn-d",
            message_id="msg-d",
        ),
        turn(
            "secret_r",
            [secret_prompt("spr", "ssr"), turn_complete()],
            "turn-r",
            message_id="msg-r",
        ),
        turn(
            "secret_a",
            [secret_prompt("spa", "ssa"), turn_complete()],
            "turn-a",
            message_id="msg-a",
        ),
    ]
    gw = gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=turns,
            prompts={
                "spd": {"kind": "secret", "revision": 1},
                "spr": {"kind": "secret", "revision": 1},
                "spa": {"kind": "secret", "revision": 1},
            },
        )
    )
    try:
        r_d = gw.post_message(
            "conv-1", "secret_d", client_msg_id="cm-d", idempotency_key="cm-d"
        )
        assert r_d.status_code == 202, r_d.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-d") == "complete",
            timeout=10.0,
            description="turn-d complete",
        )
        for _ in range(2):
            r_del = _delete_secret(gw, "conv-1", "spd")
            assert r_del.status_code in (200, 204), r_del.text
        time.sleep(0.2)
        assert not _secret_received(gw, "spd"), gw.effects()
        r_after_del = _post_secret(
            gw, "conv-1", "spd", {"clientMsgId": "d1", "value": canary}
        )
        assert r_after_del.status_code in (409, 410), r_after_del.text
        assert (
            (r_after_del.json().get("detail") or {}).get("code")
            == "challenge_unavailable"
        ), r_after_del.text

        r_r = gw.post_message(
            "conv-1", "secret_r", client_msg_id="cm-r", idempotency_key="cm-r"
        )
        assert r_r.status_code == 202, r_r.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-r") == "complete",
            timeout=10.0,
            description="turn-r complete",
        )
        r_once = _post_secret(
            gw, "conv-1", "spr", {"clientMsgId": "r1", "value": canary}
        )
        assert r_once.status_code == 200, r_once.text
        assert r_once.json().get("status") == "accepted", r_once.text
        assert canary not in r_once.text
        _wait_effects(
            gw,
            lambda effs: len(_secret_received(gw, "spr")) == 1,
            timeout=10.0,
            description="secret_received spr",
        )
        rec = _secret_received(gw, "spr")
        assert len(rec) == 1 and rec[0].get("sha256") == sha256_hex(canary), rec
        r_twice = _post_secret(
            gw, "conv-1", "spr", {"clientMsgId": "r2", "value": canary}
        )
        assert r_twice.status_code in (409, 410), r_twice.text
        time.sleep(0.2)
        assert len(_secret_received(gw, "spr")) == 1, gw.effects()

        r_a = gw.post_message(
            "conv-1", "secret_a", client_msg_id="cm-a", idempotency_key="cm-a"
        )
        assert r_a.status_code == 202, r_a.text
        _wait_snapshot(
            gw,
            "conv-1",
            lambda s: _turn_state(s, "turn-a") == "complete",
            timeout=10.0,
            description="turn-a complete",
        )
        gw.restart()
        snap = gw.snapshot("conv-1").json()
        secret_ids = {"spd", "spr", "spa"}
        assert not any(
            p.get("promptId") in secret_ids
            for p in snap.get("promptStates", [])
        ), snap
        assert not any(
            e.get("id") in secret_ids
            or (e.get("surface") or {}).get("surfaceId") in secret_ids
            for e in snap.get("entries", [])
        ), snap
        assert canary not in json.dumps(snap), (
            "S16-T4 contract: canary in snapshot after restart"
        )
        assert snap.get("pendingCount", 0) == 0, snap
        r_restart = _post_secret(
            gw, "conv-1", "spa", {"clientMsgId": "a1", "value": canary}
        )
        assert r_restart.status_code in (409, 410), r_restart.text
        assert (
            (r_restart.json().get("detail") or {}).get("code")
            == "challenge_unavailable"
        ), r_restart.text
        time.sleep(0.2)
        assert not _secret_received(gw, "spa"), gw.effects()
        assert len(_secret_received(gw)) == 1, gw.effects()

        leaks = _host_leak_paths(gw, canary)
        assert not leaks, (
            f"S16-T4 contract: canary leaked in host files: {leaks}"
        )

        cursor = ""
        for _ in range(3):
            part = collect_sse(
                gw,
                "conv-1",
                after=cursor,
                stop_types={"turn_complete"},
                timeout=5.0,
            )
            for rec in part:
                data = rec.get("data")
                if isinstance(data, dict):
                    assert data.get("type") not in (
                        "secret_prompt",
                        "secret_prompt_closed",
                    ), f"S16-T4 contract: live secret event replayed: {rec!r}"
                    payload = data.get("payload") or {}
                    assert payload.get("promptId") not in secret_ids, rec
                assert canary not in json.dumps(rec), (
                    f"S16-T4 contract: canary in replay: {rec!r}"
                )
            last_id = next(
                (r.get("id") for r in reversed(part) if r.get("id")), None
            )
            assert last_id, f"S16-T4 contract: replay missing id: {part!r}"
            cursor = last_id
        snap2 = gw.snapshot("conv-1").json()
        assert canary not in json.dumps(snap2), (
            "S16-T4 contract: canary in final snapshot"
        )
    finally:
        gw.stop()
