"""S21 — People & Access panel, revocation, honest lockout, encrypted history."""

from __future__ import annotations

import json
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from helpers.b003_ui import (
    dump_nodes,
    has_desc,
    wait_nodes,
)
from helpers.b004_identity import free_port
from helpers.b004_ui import (
    assert_chat_gone,
    assert_no_owner_ui,
    boot_identity_app,
    broadcast_panel_seam_best_effort,
    has_any_desc,
    lockout_text,
    relaunch_and_auth,
    wait_identity_tag,
    wait_lockout_screen,
)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _detail(resp) -> dict:
    body = resp.json()
    detail = body.get("detail")
    assert isinstance(detail, dict), (
        f"error body must be {{'detail': {{'code','message'}}}}: {body!r}"
    )
    assert isinstance(detail.get("code"), str), detail
    assert isinstance(detail.get("message"), str), detail
    return detail


def _find_person(state: dict, person_id: str):
    for person in state.get("persons", []):
        if person.get("personId") == person_id:
            return person
    return None


def _find_device(state: dict, device_id: str):
    for person in state.get("persons", []):
        for device in person.get("devices", []):
            if device.get("deviceId") == device_id:
                return device
    return None


def _create_conversation(stack, token: str, cid: str, title: str) -> dict:
    with stack.client(token) as client:
        resp = client.post(
            "/v1/conversations",
            json={"conversationId": cid, "title": title},
        )
    assert resp.status_code == 201, (
        f"POST /v1/conversations expected 201, got {resp.status_code}"
    )
    return resp.json()


def _post_message(stack, token: str, cid: str, text: str, key: str):
    body = {
        "clientMsgId": key,
        "text": text,
        "queuedAt": datetime.now(timezone.utc).isoformat(),
    }
    with stack.client(token) as client:
        return client.post(
            f"/v1/conversations/{cid}/messages",
            json=body,
            headers={"Idempotency-Key": key},
        )


def _conversation_exists_in_store(stack, cid: str) -> bool:
    candidates = []
    chat_db = stack.state_dir / "chat.sqlite3"
    if chat_db.is_file():
        candidates.append(chat_db)
    for pattern in ("*.sqlite3", "*.db"):
        for path in sorted(stack.state_dir.rglob(pattern)):
            if path.is_file() and path not in candidates:
                candidates.append(path)
    if stack.identity_db_path.is_file() and stack.identity_db_path not in candidates:
        candidates.append(stack.identity_db_path)
    for path in candidates:
        try:
            conn = sqlite3.connect(str(path), timeout=5)
        except sqlite3.Error:
            continue
        try:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            ]
            for table in tables:
                if table.lower() != "conversations":
                    continue
                cols = [
                    row[1]
                    for row in conn.execute(f'PRAGMA table_info("{table}")')
                ]
                if "cid" in cols:
                    row = conn.execute(
                        f'SELECT 1 FROM "{table}" WHERE cid = ?', (cid,)
                    ).fetchone()
                    if row is not None:
                        return True
                else:
                    for row in conn.execute(f'SELECT * FROM "{table}"'):
                        if cid in str(row):
                            return True
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    return False


def _spawn_panel_expect_nonzero(stack, args, overrides, label: str) -> None:
    port = free_port()
    env = stack.panel_env(overrides=overrides)
    log_path = stack.work_dir / f"panel_refusal_{label}.log"
    argv = [
        sys.executable,
        "-m",
        "horizon_gateway.access_panel",
        *list(args),
        "--port",
        str(port),
    ]
    with log_path.open("w", encoding="utf-8") as fh:
        proc = subprocess.Popen(
            argv,
            cwd=str(stack.repo_root / "gateway"),
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and proc.poll() is None:
        time.sleep(0.1)
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        pytest.fail(
            f"S21-T1 contract: access_panel kept running for 10 s with "
            f"{label}; expected a non-zero exit. Log tail:\n"
            f"{_read_text(log_path)[-800:]}"
        )
    assert proc.returncode != 0, (
        f"S21-T1 contract: access_panel exited 0 with {label}; expected "
        f"non-zero. Log tail:\n{_read_text(log_path)[-800:]}"
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        assert sock.connect_ex(("127.0.0.1", port)) != 0, (
            f"S21-T1 contract: access_panel still accepting connections on "
            f"127.0.0.1:{port} after non-loopback refusal ({label})"
        )


def _assert_secondary_panel_denied(stack, secondary: dict, owner: dict) -> None:
    epoch_before = stack.panel_state().get("epoch")
    with stack.client(secondary["token"]) as client:
        people = client.get("/v1/admin/people")
        audit = client.get("/v1/admin/audit")
    assert people.status_code == 403, (
        f"S21-T2: SECONDARY GET /v1/admin/people expected 403, got "
        f"{people.status_code}"
    )
    assert audit.status_code == 403, (
        f"S21-T2: SECONDARY GET /v1/admin/audit expected 403, got "
        f"{audit.status_code}"
    )
    kill = stack.kill_switch_owner(secondary["token"])
    assert kill.status_code == 403, (
        f"S21-T2: SECONDARY POST /v1/admin/kill-switch expected 403, got "
        f"{kill.status_code}"
    )
    state_after = stack.panel_state()
    assert state_after.get("epoch") == epoch_before, (
        "S21-T2: SECONDARY kill-switch attempt changed the global epoch"
    )
    with stack.client(owner["token"]) as client:
        owner_me = client.get("/v1/identity/me")
    assert owner_me.status_code == 200, (
        f"S21-T2: owner token invalidated by rejected secondary kill switch: "
        f"{owner_me.status_code}"
    )
    with stack.client(secondary["token"]) as client:
        sec_me = client.get("/v1/identity/me")
    assert sec_me.status_code == 200, (
        f"S21-T2: secondary token invalidated by rejected kill switch: "
        f"{sec_me.status_code}"
    )

    with stack.client(owner["token"]) as client:
        people_ok = client.get("/v1/admin/people")
    assert people_ok.status_code == 200, (
        f"S21-T2: OWNER GET /v1/admin/people expected 200, got "
        f"{people_ok.status_code}"
    )
    people_text = json.dumps(people_ok.json())
    assert owner["personId"] in people_text, (
        "S21-T2: admin people payload missing owner personId"
    )
    assert secondary["personId"] in people_text, (
        "S21-T2: admin people payload missing secondary personId"
    )
    assert secondary["deviceId"] in people_text, (
        "S21-T2: admin people payload missing device entry"
    )
    assert "active" in people_text.lower(), (
        "S21-T2: admin people payload missing device/person statuses"
    )

    with stack.panel_client(token=secondary["token"]) as panel:
        state_resp = panel.get("/panel/api/state")
        invite_resp = panel.post(
            "/panel/api/invites", json={"personLabel": "Nope"}
        )
    assert state_resp.status_code == 403, (
        f"S21-T2: panel state with SECONDARY bearer expected 403, got "
        f"{state_resp.status_code}"
    )
    assert invite_resp.status_code == 403, (
        f"S21-T2: panel invite issuance with SECONDARY bearer expected 403, "
        f"got {invite_resp.status_code}"
    )
    assert isinstance(stack.panel_state(), dict), (
        "S21-T2: no-header loopback panel access must remain allowed"
    )


def test_S21_T1_panel_lists_persons_devices_statuses_audit(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Tanuja", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()

    state = stack.panel_state()
    for key in ("persons", "invites", "audit", "epoch", "ownerPairingChallenge"):
        assert key in state, f"S21-T1: panel state missing key {key!r}"
    assert isinstance(state.get("epoch"), int), state.get("epoch")

    owner_person = _find_person(state, owner["personId"])
    b_person = _find_person(state, secondary["personId"])
    assert owner_person is not None, "S21-T1: owner person missing from panel state"
    assert b_person is not None, "S21-T1: secondary person missing from panel state"
    assert owner_person.get("role") == "OWNER", owner_person.get("role")
    assert b_person.get("role") == "SECONDARY", b_person.get("role")
    assert owner_person.get("status") == "active", owner_person
    assert b_person.get("status") == "active", b_person
    assert owner_person.get("displayName"), owner_person
    assert b_person.get("displayName"), b_person
    assert "tanuja" in b_person["displayName"].lower(), b_person

    owner_device = next(
        (
            d
            for d in owner_person.get("devices", [])
            if d.get("deviceId") == owner["deviceId"]
        ),
        None,
    )
    b_device = next(
        (
            d
            for d in b_person.get("devices", [])
            if d.get("deviceId") == secondary["deviceId"]
        ),
        None,
    )
    assert owner_device is not None, "S21-T1: owner device missing"
    assert b_device is not None, "S21-T1: secondary device missing"
    assert owner_device.get("name") == "Owner phone", owner_device
    assert b_device.get("name") == "Pixel B", b_device
    assert owner_device.get("status") == "active", owner_device
    assert b_device.get("status") == "active", b_device
    assert owner_device.get("pairedAt"), owner_device
    assert b_device.get("pairedAt"), b_device

    state_text = json.dumps(state)
    for secret_value, label in (
        (owner["token"], "owner token"),
        (secondary["token"], "secondary token"),
        (invite["code"], "invite code"),
    ):
        assert secret_value not in state_text, (
            f"S21-T1: raw {label} returned in panel state"
        )

    with stack.panel_client() as panel:
        html_resp = panel.get("/panel/")
    assert html_resp.status_code == 200, html_resp.status_code
    assert "text/html" in html_resp.headers.get("content-type", "").lower(), (
        html_resp.headers.get("content-type")
    )
    html = html_resp.text
    low = html.lower()
    assert "audit" in low, "S21-T1: panel HTML lacks an audit section"
    assert owner_person["displayName"].lower() in low, (
        "S21-T1: panel HTML missing owner display name"
    )
    assert b_person["displayName"].lower() in low, (
        "S21-T1: panel HTML missing secondary display name"
    )
    assert "owner phone" in low, "S21-T1: panel HTML missing owner device name"
    assert "pixel b" in low, "S21-T1: panel HTML missing secondary device name"
    assert owner["token"] not in html, (
        "S21-T1: raw owner token returned by panel HTML"
    )
    assert secondary["token"] not in html, (
        "S21-T1: raw secondary token returned by panel HTML"
    )

    entries = stack.audit_entries()
    assert entries, "S21-T1: audit log is empty"
    ids = [entry.get("id") for entry in entries]
    assert all(isinstance(i, int) for i in ids), f"S21-T1: non-int audit ids: {ids}"
    assert ids == sorted(ids), f"S21-T1: audit ids not ascending: {ids}"
    assert len(set(ids)) == len(ids), f"S21-T1: duplicate audit ids: {ids}"
    for entry in entries:
        for field in ("id", "ts", "actor", "action"):
            assert field in entry, (
                f"S21-T1: audit entry missing {field!r}: {entry!r}"
            )
    actions = [entry.get("action") for entry in entries]
    assert "device_paired" in actions, (
        f"S21-T1: audit missing device_paired: {actions!r}"
    )
    assert "owner_paired" in actions, (
        f"S21-T1: audit missing owner_paired: {actions!r}"
    )
    assert "invite_issued" in actions, f"S21-T1: missing invite_issued: {actions!r}"
    assert "invite_redeemed" in actions, (
        f"S21-T1: missing invite_redeemed: {actions!r}"
    )
    audit_text = json.dumps(entries)
    for secret_value, label in (
        (owner["token"], "owner token"),
        (secondary["token"], "secondary token"),
        (invite["code"], "invite code"),
    ):
        assert secret_value not in audit_text, (
            f"S21-T1: raw {label} in audit entries"
        )


def test_S21_T1_panel_lists_persons_devices_statuses_audit_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")

    # Panel refuses non-loopback binds (--host and env) without listening.
    _spawn_panel_expect_nonzero(
        stack,
        ["--host", "0.0.0.0"],
        None,
        "host_0000",
    )
    _spawn_panel_expect_nonzero(
        stack,
        [],
        {"HORIZON_PANEL_HOST": "0.0.0.0"},
        "env_host_0000",
    )

    # Requests from a non-loopback peer are rejected with 403.
    remote_stack = identity_factory(env={"HORIZON_TEST_CLIENT_ADDR": "192.168.1.50"})
    with remote_stack.panel_client() as panel:
        state_resp = panel.get("/panel/api/state")
        page_resp = panel.get("/panel/")
    assert state_resp.status_code == 403, (
        f"S21-T1 contract: remote peer panel state expected 403, got "
        f"{state_resp.status_code}"
    )
    assert page_resp.status_code == 403, (
        f"S21-T1 contract: remote peer panel page expected 403, got "
        f"{page_resp.status_code}"
    )

    # The gateway does not serve the panel.
    with stack.client(owner["token"]) as client:
        gw_page = client.get("/panel/")
        gw_state = client.get("/panel/api/state")
    assert gw_page.status_code in (404, 401), (
        f"S21-T1 contract: gateway served /panel/ with {gw_page.status_code}"
    )
    assert gw_state.status_code in (404, 401), (
        f"S21-T1 contract: gateway served /panel/api/state with "
        f"{gw_state.status_code}"
    )


def test_S21_T2_secondary_denied_admin_panel_403_no_mobile_panel(
    phone, repo_root, identity_factory
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()
    _create_conversation(stack, secondary["token"], "conv-1", "B main")

    _assert_secondary_panel_denied(stack, secondary, owner)

    boot_identity_app(phone, repo_root, stack, secondary["token"])
    wait_identity_tag(phone, secondary["personId"], timeout=10.0)
    nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_chat_screen")
        and has_desc(ns, "horizon_role_secondary"),
        timeout=10.0,
        description="secondary chat screen and role tag",
    )
    assert_no_owner_ui(nodes)

    def dump_blob(ns) -> str:
        return " ".join(f"{n.desc} {n.text}" for n in ns).lower()

    blob = dump_blob(nodes)
    for forbidden in (
        "people & access",
        "people_access",
        "panel/api",
        "kill switch",
        "kill-switch",
        "owner pairing",
        "owner-pairing",
    ):
        assert forbidden not in blob, (
            f"S21-T2: secondary dump exposed panel content {forbidden!r}"
        )

    broadcast_panel_seam_best_effort(phone)
    time.sleep(1.0)
    after = dump_nodes(phone)
    assert_no_owner_ui(after)
    assert not has_any_desc(
        after,
        (
            "horizon_panel",
            "horizon_people_access",
            "horizon_admin",
            "horizon_owner_",
        ),
    ), "S21-T2: PANEL seam opened panel/admin controls for SECONDARY"
    blob_after = dump_blob(after)
    assert "people & access" not in blob_after, (
        "S21-T2: PANEL seam opened a People & Access screen for SECONDARY"
    )
    assert has_desc(after, "horizon_chat_screen"), (
        "S21-T2: secondary session left the chat screen after PANEL seam"
    )


def test_S21_T2_secondary_denied_admin_panel_403_no_mobile_panel_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    _assert_secondary_panel_denied(stack, redeemed.json(), owner)


def test_S21_T3_revoked_device_sse_drops_honest_lockout(
    phone, repo_root, identity_factory
) -> None:
    stack = identity_factory(env={"HORIZON_SSE_HEARTBEAT_SECONDS": "0.2"})
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()
    _create_conversation(stack, secondary["token"], "conv-1", "B main")

    boot_identity_app(phone, repo_root, stack, secondary["token"])
    wait_identity_tag(phone, secondary["personId"], timeout=10.0)
    wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_chat_screen"),
        timeout=10.0,
        description="chat screen before revocation",
    )

    reader = stack.open_sse("conv-1", secondary["token"])
    try:
        opened = reader.wait_opened(timeout=5.0)
        assert opened == 200, (
            f"S21-T3: B SSE stream expected 200, got {opened}"
        )
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if reader.records() or reader.is_closed():
                break
            time.sleep(0.05)
        assert not reader.is_closed(), (
            "S21-T3: B SSE stream closed before revocation"
        )

        revoked = stack.revoke_device(secondary["deviceId"])
        assert revoked.status_code == 200, (
            f"S21-T3: device revoke expected 200, got {revoked.status_code}"
        )
        revoke_body = revoked.json()
        assert revoke_body.get("status") == "revoked", revoke_body
        assert revoke_body.get("revokedAt"), revoke_body
        if "deviceId" in revoke_body:
            assert revoke_body["deviceId"] == secondary["deviceId"]

        entries = stack.audit_entries()
        assert any(
            e.get("action") == "device_revoked" for e in entries
        ), "S21-T3: audit missing device_revoked"
        state = stack.panel_state()
        device = _find_device(state, secondary["deviceId"])
        assert device is not None, "S21-T3: device missing from panel state"
        assert device.get("status") == "revoked", device

        assert reader.wait_closed(timeout=5.0), (
            "S21-T3: open SSE stream did not drop within 5 s after revocation"
        )
    finally:
        reader.close()

    for path in ("/v1/identity/me", "/v1/conversations"):
        with stack.client(secondary["token"]) as client:
            resp = client.get(path)
        assert resp.status_code == 401, (
            f"S21-T3: revoked token GET {path} expected 401, got "
            f"{resp.status_code}"
        )
        assert "bearer" in (
            resp.headers.get("www-authenticate", "").lower()
        ), f"S21-T3: missing WWW-Authenticate on {path}"
        detail = _detail(resp)
        assert detail.get("code") == "device_revoked", detail
        message = detail.get("message", "")
        assert "device revoked" in message.lower(), (
            f"S21-T3: message must state the device was revoked: {message!r}"
        )
        assert message.strip().lower() != "unauthorized", (
            "S21-T3: bare 'unauthorized' is not an honest revocation reason"
        )
        assert len(message.split()) >= 3, (
            f"S21-T3: message must be human-readable: {message!r}"
        )

    reader2 = stack.open_sse("conv-1", secondary["token"])
    try:
        reconnect = reader2.wait_opened(timeout=5.0)
        assert reconnect == 401, (
            f"S21-T3: reconnecting SSE with revoked token expected 401, got "
            f"{reconnect}"
        )
        assert "device_revoked" in reader2.body_text, (
            "S21-T3: reconnecting SSE error body lacks device_revoked code"
        )
    finally:
        reader2.close()

    nodes = wait_lockout_screen(phone, timeout=10.0)
    text = lockout_text(nodes).lower()
    assert "access revoked" in text, (
        f"S21-T3: lockout screen must state access revoked, visible text: "
        f"{text!r}"
    )
    assert_chat_gone(nodes)

    relaunch_and_auth(phone)
    nodes_after = wait_lockout_screen(phone, timeout=10.0)
    text_after = lockout_text(nodes_after).lower()
    assert "access revoked" in text_after, (
        f"S21-T3: lockout screen lost its reason after relaunch: "
        f"{text_after!r}"
    )
    assert_chat_gone(nodes_after)


def test_S21_T3_revoked_device_sse_drops_honest_lockout_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()

    revoked = stack.revoke_person(secondary["personId"])
    assert revoked.status_code == 200, (
        f"S21-T3 contract: person revoke expected 200, got "
        f"{revoked.status_code}"
    )
    body = revoked.json()
    assert body.get("status") == "revoked", body
    if "personId" in body:
        assert body["personId"] == secondary["personId"]

    entries = stack.audit_entries()
    assert any(
        e.get("action") == "person_revoked" for e in entries
    ), "S21-T3 contract: audit missing person_revoked"
    state = stack.panel_state()
    person = _find_person(state, secondary["personId"])
    assert person is not None, "S21-T3 contract: person missing from state"
    assert person.get("status") == "revoked", person
    assert person.get("devices"), "S21-T3 contract: person has no devices entry"
    assert all(
        d.get("status") == "revoked" for d in person.get("devices", [])
    ), f"S21-T3 contract: person devices not all revoked: {person['devices']!r}"

    for path in ("/v1/identity/me", "/v1/conversations"):
        with stack.client(secondary["token"]) as client:
            resp = client.get(path)
        assert resp.status_code == 401, (
            f"S21-T3 contract: revoked person GET {path} expected 401, got "
            f"{resp.status_code}"
        )
        detail = _detail(resp)
        assert detail.get("code") == "access_revoked", detail
        message = detail.get("message", "")
        assert "access revoked" in message.lower(), (
            f"S21-T3 contract: message must state access revoked: {message!r}"
        )
        assert message.strip().lower() != "unauthorized"

    with stack.client(owner["token"]) as client:
        owner_me = client.get("/v1/identity/me")
    assert owner_me.status_code == 200, (
        f"S21-T3 contract: owner token affected by secondary person revoke: "
        f"{owner_me.status_code}"
    )
    assert owner_me.json().get("personId") == owner["personId"]


def test_S21_T4_revoked_history_encrypted_unreadable(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()

    _create_conversation(stack, secondary["token"], "conv-b", "B history")
    canary = "canary_" + secrets.token_hex(10)
    key = "canary-msg-" + secrets.token_hex(4)
    sent = _post_message(stack, secondary["token"], "conv-b", canary, key)
    assert sent.status_code == 202, (
        f"S21-T4: posting canary message expected 202, got {sent.status_code}"
    )

    deadline = time.monotonic() + 10.0
    processed = False
    while time.monotonic() < deadline:
        with stack.client(secondary["token"]) as client:
            snap = client.get("/v1/conversations/conv-b")
        if snap.status_code == 200:
            data = snap.json()
            entries = data.get("entries", [])
            assistant_text = " ".join(
                e.get("text", "")
                for e in entries
                if isinstance(e, dict)
                and e.get("role") == "assistant"
                and isinstance(e.get("text"), str)
            )
            if canary in assistant_text and not (data.get("activeTurns") or []):
                processed = True
                break
        time.sleep(0.2)
    assert processed, (
        "S21-T4: canary turn was not processed within 10 s"
    )

    leaks_active = stack.scan_for_plaintext(canary)
    assert leaks_active == [], (
        "S21-T4: canary stored as plaintext while active in: "
        f"{leaks_active}"
    )

    revoked = stack.revoke_device(secondary["deviceId"])
    assert revoked.status_code == 200, (
        f"S21-T4: revoke expected 200, got {revoked.status_code}"
    )
    leaked = stack.scan_for_plaintext(canary)
    assert leaked == [], (
        "S21-T4: canary stored as plaintext after revocation in: "
        f"{leaked}"
    )
    for path, label in (
        (stack.requests_path, "requests.jsonl"),
        (stack.effects_path, "effects"),
        (stack.gateway_log_path, "gateway log"),
    ):
        data = path.read_bytes() if path.is_file() else b""
        assert canary.encode("utf-8") not in data, (
            f"S21-T4: canary present in {label}"
        )

    with stack.client(secondary["token"]) as client:
        snapshot = client.get("/v1/conversations/conv-b")
        listed = client.get("/v1/conversations")
        prompt_key = "revoked-prompt-" + secrets.token_hex(4)
        prompt_resp = client.post(
            "/v1/conversations/conv-b/prompts/p1/responses",
            json={
                "clientMsgId": prompt_key,
                "promptRevision": 1,
                "answer": {"kind": "decision", "decision": "approve"},
            },
            headers={"Idempotency-Key": prompt_key},
        )
    for label, resp in (
        ("snapshot", snapshot),
        ("list", listed),
        ("prompt response", prompt_resp),
    ):
        assert resp.status_code == 401, (
            f"S21-T4: revoked token {label} expected 401, got "
            f"{resp.status_code}"
        )
        detail = _detail(resp)
        assert detail.get("code") == "device_revoked", detail

    reader = stack.open_sse("conv-b", secondary["token"])
    try:
        sse_status = reader.wait_opened(timeout=5.0)
        assert sse_status == 401, (
            f"S21-T4: revoked token SSE expected 401, got {sse_status}"
        )
        assert "device_revoked" in reader.body_text
    finally:
        reader.close()

    assert _conversation_exists_in_store(stack, "conv-b"), (
        "S21-T4: conversation history record was deleted from the chat store"
    )
    final_leaks = stack.scan_for_plaintext(canary)
    assert final_leaks == [], (
        f"S21-T4: canary stored as plaintext in: {final_leaks}"
    )


def test_S21_T5_audit_log_append_only_trigger(identity_factory) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite_b = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite_b["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()
    invite_c = stack.issue_invite("Revoked", device_name="Pixel C")
    assert stack.revoke_invite(invite_c["inviteId"]).status_code == 200
    assert stack.revoke_device(secondary["deviceId"]).status_code == 200

    db_path = stack.identity_db_path
    assert db_path.is_file(), "S21-T5: identity DB file missing"

    conn = sqlite3.connect(str(db_path), timeout=10)
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        ]
        assert "audit_log" in tables, (
            f"S21-T5: audit_log table missing; tables={tables!r}"
        )
        cols = [
            row[1]
            for row in conn.execute("PRAGMA table_info(audit_log)")
        ]
        for col in ("id", "ts", "actor", "action"):
            assert col in cols, (
                f"S21-T5: audit_log missing column {col!r}: {cols!r}"
            )
        before_rows = conn.execute(
            "SELECT id, ts, actor, action FROM audit_log ORDER BY id"
        ).fetchall()
        assert before_rows, "S21-T5: audit_log has no rows"
    finally:
        conn.close()

    for sql, label in (
        ("UPDATE audit_log SET action='tampered'", "UPDATE"),
        ("DELETE FROM audit_log", "DELETE"),
    ):
        conn = sqlite3.connect(str(db_path), timeout=10)
        raised = None
        try:
            conn.execute(sql)
            conn.commit()
        except sqlite3.DatabaseError as exc:
            raised = exc
        finally:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            conn.close()
        assert raised is not None, (
            f"S21-T5: {label} on audit_log was not blocked by a trigger"
        )

    conn = sqlite3.connect(str(db_path), timeout=10)
    try:
        after_rows = conn.execute(
            "SELECT id, ts, actor, action FROM audit_log ORDER BY id"
        ).fetchall()
        triggers = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND (tbl_name='audit_log' OR "
            "lower(coalesce(sql,'')) LIKE '%audit_log%')"
        ).fetchall()
    finally:
        conn.close()
    assert after_rows == before_rows, (
        "S21-T5: audit_log rows changed after blocked UPDATE/DELETE"
    )
    assert triggers, (
        "S21-T5: sqlite_master has no trigger referencing audit_log"
    )

    with stack.panel_client() as panel:
        for method, path in (
            ("DELETE", "/panel/api/audit"),
            ("DELETE", "/panel/api/audit/1"),
            ("PUT", "/panel/api/audit"),
            ("PATCH", "/panel/api/audit"),
            ("PUT", "/panel/api/audit/1"),
            ("PATCH", "/panel/api/audit/1"),
        ):
            resp = panel.request(method, path)
            assert resp.status_code in (404, 405), (
                f"S21-T5: {method} {path} expected 404/405, got "
                f"{resp.status_code}"
            )
    with stack.client(owner["token"]) as client:
        for method, path in (
            ("DELETE", "/v1/admin/audit"),
            ("PUT", "/v1/admin/audit"),
            ("PATCH", "/v1/admin/audit"),
        ):
            resp = client.request(method, path)
            assert resp.status_code in (404, 405), (
                f"S21-T5: gateway {method} {path} expected 404/405, got "
                f"{resp.status_code}"
            )

    entries = stack.audit_entries()
    assert [e.get("id") for e in entries] == [r[0] for r in before_rows], (
        "S21-T5: GET /panel/api/audit entries changed after denied mutations"
    )
    assert [e.get("action") for e in entries] == [
        r[3] for r in before_rows
    ], "S21-T5: audit actions changed after denied mutations"
    ids = [e.get("id") for e in entries]
    assert ids == sorted(ids), f"S21-T5: audit ids not ascending: {ids}"
