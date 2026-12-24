"""S22 — kill switch, persisted lockout, remote pairing rejection, re-pairing."""

from __future__ import annotations

import json
import secrets
import time

from helpers.b003_ui import has_desc, wait_nodes
from helpers.b004_identity import parse_ts
from helpers.b004_ui import (
    assert_chat_gone,
    boot_identity_app,
    lockout_text,
    relaunch_and_auth,
    wait_identity_tag,
    wait_lockout_screen,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _detail(resp) -> dict:
    body = resp.json()
    detail = body.get("detail")
    assert isinstance(detail, dict), (
        f"error body must be {{'detail': {{'code','message'}}}}: {body!r}"
    )
    assert isinstance(detail.get("code"), str), detail
    assert isinstance(detail.get("message"), str), detail
    return detail


def _assert_locked_out(resp, label: str) -> dict:
    assert resp.status_code == 401, (
        f"{label}: expected 401 host_locked_out, got {resp.status_code}: "
        f"{resp.text[:400]}"
    )
    assert "bearer" in resp.headers.get("www-authenticate", "").lower(), (
        f"{label}: missing WWW-Authenticate: Bearer"
    )
    detail = _detail(resp)
    assert detail.get("code") == "host_locked_out", detail
    message = detail.get("message", "")
    low = message.lower()
    assert "locked out" in low, (
        f"{label}: message must say locked out: {message!r}"
    )
    assert "mac" in low, (
        f"{label}: message must point to re-pairing at the Mac: {message!r}"
    )
    return detail


def _assert_401_wrong_or_locked(resp, label: str) -> dict:
    assert resp.status_code == 401, (
        f"{label}: expected 401, got {resp.status_code}: {resp.text[:400]}"
    )
    detail = _detail(resp)
    assert detail.get("code") in (
        "host_locked_out",
        "access_revoked",
        "device_revoked",
    ), detail
    message = detail.get("message", "").lower()
    assert ("locked out" in message) or ("revoked" in message), (
        f"{label}: message must explain the lockout/revocation: {message!r}"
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


def _count_action(entries: list, action: str) -> int:
    return sum(1 for entry in entries if entry.get("action") == action)


def _open_stream(stack, cid: str, token: str, label: str):
    reader = stack.open_sse(cid, token)
    status = reader.wait_opened(timeout=5.0)
    assert status == 200, (
        f"{label}: SSE GET /v1/conversations/{cid}/events expected 200, got "
        f"{status}: {reader.body_text[:400]}"
    )
    return reader


# ---------------------------------------------------------------------------
# S22-T1
# ---------------------------------------------------------------------------


def test_S22_T1_kill_switch_severs_all_tokens_including_owner(
    identity_factory,
) -> None:
    stack = identity_factory(env={"HORIZON_SSE_HEARTBEAT_SECONDS": "0.2"})
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    _create_conversation(stack, owner["token"], "conv-owner", "Owner main")
    _create_conversation(stack, b["token"], "conv-b", "B main")

    reader_o = _open_stream(stack, "conv-owner", owner["token"], "S22-T1 owner")
    reader_b = _open_stream(stack, "conv-b", b["token"], "S22-T1 secondary")
    try:
        time.sleep(0.4)
        assert not reader_o.is_closed(), (
            "S22-T1: owner SSE stream closed before the kill switch"
        )
        assert not reader_b.is_closed(), (
            "S22-T1: secondary SSE stream closed before the kill switch"
        )

        resp = stack.kill_switch_host()
        assert resp.status_code == 200, (
            f"S22-T1: POST /panel/api/kill-switch expected 200, got "
            f"{resp.status_code}: {resp.text[:400]}"
        )
        body = resp.json()
        assert isinstance(body, dict), body
        epoch = body.get("epoch")
        assert isinstance(epoch, int) and not isinstance(epoch, bool), body
        assert epoch >= 1, f"S22-T1: kill switch epoch must be >= 1: {body!r}"
        assert body.get("activatedAt"), body

        entries = stack.audit_entries()
        assert _count_action(entries, "kill_switch") >= 1, (
            f"S22-T1: audit missing kill_switch: {entries!r}"
        )

        state = stack.panel_state()
        assert isinstance(state.get("epoch"), int), state.get("epoch")
        assert state["epoch"] >= 1, state.get("epoch")
        assert state["epoch"] >= epoch, (
            f"S22-T1: panel state epoch {state['epoch']} behind kill switch "
            f"response epoch {epoch}"
        )

        for token, label in ((owner["token"], "owner"), (b["token"], "secondary")):
            for path in ("/v1/identity/me", "/v1/conversations"):
                with stack.client(token) as client:
                    r = client.get(path)
                _assert_locked_out(r, f"S22-T1 {label} GET {path}")

        assert reader_o.wait_closed(timeout=5.0), (
            "S22-T1: owner SSE stream did not close within 5 s of the kill switch"
        )
        assert reader_b.wait_closed(timeout=5.0), (
            "S22-T1: secondary SSE stream did not close within 5 s of the kill switch"
        )
    finally:
        reader_o.close()
        reader_b.close()

    stack.restart_gateway()
    for token, label in (
        (owner["token"], "owner after restart"),
        (b["token"], "secondary after restart"),
    ):
        with stack.client(token) as client:
            r = client.get("/v1/identity/me")
        _assert_locked_out(r, f"S22-T1 {label}")

    state_after = stack.panel_state()
    assert state_after.get("epoch") >= 1, (
        f"S22-T1: kill switch epoch not persisted across restart: "
        f"{state_after.get('epoch')!r}"
    )


def test_S22_T1_kill_switch_severs_all_tokens_including_owner_contract(
    identity_factory,
) -> None:
    # Owner-phone panic button also locks out the invoker and every device.
    stack = identity_factory(env={"HORIZON_SSE_HEARTBEAT_SECONDS": "0.2"})
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    c = _pair_secondary(stack, "Cara", "Pixel C")
    epoch_before = int(stack.panel_state().get("epoch") or 0)

    resp = stack.kill_switch_owner(owner["token"])
    assert resp.status_code == 200, (
        f"S22-T1 contract: OWNER POST /v1/admin/kill-switch expected 200, got "
        f"{resp.status_code}: {resp.text[:400]}"
    )
    body = resp.json()
    assert isinstance(body.get("epoch"), int), body
    assert body["epoch"] >= 1 and body["epoch"] > epoch_before, (
        f"S22-T1 contract: epoch did not increase: before={epoch_before}, "
        f"body={body!r}"
    )
    entries = stack.audit_entries()
    assert _count_action(entries, "kill_switch") >= 1, (
        f"S22-T1 contract: audit missing kill_switch: {entries!r}"
    )
    state = stack.panel_state()
    assert state.get("epoch") >= 1, state.get("epoch")

    for token, label in (
        (owner["token"], "owner/invoker"),
        (b["token"], "secondary B"),
        (c["token"], "secondary C"),
    ):
        with stack.client(token) as client:
            r = client.get("/v1/identity/me")
        _assert_locked_out(r, f"S22-T1 contract {label}")

    # A SECONDARY kill-switch attempt on a fresh stack is 403 and harmless.
    stack2 = identity_factory()
    owner2 = stack2.pair_owner("Owner phone 2")
    b2 = _pair_secondary(stack2, "Bea 2", "Pixel B2")
    epoch2_before = stack2.panel_state().get("epoch")
    resp2 = stack2.kill_switch_owner(b2["token"])
    assert resp2.status_code == 403, (
        f"S22-T1 contract: SECONDARY POST /v1/admin/kill-switch expected 403, "
        f"got {resp2.status_code}: {resp2.text[:400]}"
    )
    state2 = stack2.panel_state()
    assert state2.get("epoch") == epoch2_before, (
        f"S22-T1 contract: SECONDARY attempt changed epoch from "
        f"{epoch2_before!r} to {state2.get('epoch')!r}"
    )
    assert not any(
        e.get("action") == "kill_switch" for e in stack2.audit_entries()
    ), "S22-T1 contract: rejected SECONDARY kill switch wrote an audit entry"
    for token, label in ((owner2["token"], "owner"), (b2["token"], "secondary")):
        with stack2.client(token) as client:
            me = client.get("/v1/identity/me")
        assert me.status_code == 200, (
            f"S22-T1 contract: rejected SECONDARY kill switch invalidated "
            f"{label} token: {me.status_code}: {me.text[:300]}"
        )


# ---------------------------------------------------------------------------
# S22-T2
# ---------------------------------------------------------------------------


def test_S22_T2_post_kill_switch_lockout_no_remote_recovery(
    phone, repo_root, identity_factory
) -> None:
    stack = identity_factory(env={"HORIZON_SSE_HEARTBEAT_SECONDS": "0.2"})
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")
    pending_invite = stack.issue_invite("Late", device_name="Pixel Late")
    _create_conversation(stack, owner["token"], "conv-1", "Owner main")

    boot_identity_app(phone, repo_root, stack, owner["token"])
    wait_identity_tag(phone, owner["personId"], timeout=10.0)
    wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_chat_screen")
        and has_desc(ns, "horizon_role_owner"),
        timeout=10.0,
        description="owner chat screen with horizon_role_owner",
    )

    killed = stack.kill_switch_host()
    assert killed.status_code == 200, (
        f"S22-T2: kill switch expected 200, got {killed.status_code}: "
        f"{killed.text[:400]}"
    )
    assert int(killed.json().get("epoch") or 0) >= 1, killed.json()

    # Device must surface honest lockout within 10 s of the kill switch.
    nodes = wait_lockout_screen(phone, timeout=10.0)
    text = lockout_text(nodes).lower()
    assert "locked out" in text, (
        f"S22-T2: lockout screen must say 'locked out', visible text: {text!r}"
    )
    assert "mac" in text, (
        f"S22-T2: lockout screen must point to the Mac, visible text: {text!r}"
    )
    assert_chat_gone(nodes)

    with stack.client(owner["token"]) as client:
        owner_me = client.get("/v1/identity/me")
    _assert_locked_out(owner_me, "S22-T2 owner token")

    with stack.client(b["token"]) as client:
        b_me = client.get("/v1/identity/me")
    _assert_401_wrong_or_locked(b_me, "S22-T2 secondary token")

    redeemed = stack.redeem(pending_invite["code"], "Pixel Late")
    assert redeemed.status_code == 403, (
        f"S22-T2: invite redeem while locked out expected 403, got "
        f"{redeemed.status_code}: {redeemed.text[:400]}"
    )
    redeem_detail = _detail(redeemed)
    assert redeem_detail.get("code") == "host_locked_out", redeem_detail
    assert "locked out" in redeem_detail.get("message", "").lower(), redeem_detail

    # A remote peer must not be able to recover via owner pairing or any
    # owner-regeneration helper.
    entries_before = stack.audit_entries()
    owner_paired_before = _count_action(entries_before, "owner_paired")
    challenge = stack.issue_challenge()
    assert challenge.get("challengeId") and challenge.get("code"), challenge

    remote = stack.spawn_shared_gateway(
        {"HORIZON_TEST_CLIENT_ADDR": "203.0.113.7"}
    )
    remote_pair = remote.pair_owner_physical(challenge, "Remote owner")
    assert remote_pair.status_code == 403, (
        f"S22-T2: remote physical pairing expected 403, got "
        f"{remote_pair.status_code}: {remote_pair.text[:400]}"
    )
    remote_detail = _detail(remote_pair)
    assert remote_detail.get("code") == "physical_required", remote_detail
    remote_msg = remote_detail.get("message", "").lower()
    assert "physical access" in remote_msg and "mac" in remote_msg, remote_detail

    for method, path in (
        ("POST", "/v1/admin/owner-regenerate"),
        ("POST", "/v1/pairing/owner-remote"),
        ("POST", "/v1/owner/recover"),
        ("POST", "/v1/pairing/owner-physical/challenge"),
    ):
        r = remote.gateway_request(method, path, json={})
        assert r.status_code in (403, 404, 405), (
            f"S22-T2: remote {method} {path} expected 403/404/405, got "
            f"{r.status_code}: {r.text[:300]}"
        )

    entries_after = stack.audit_entries()
    assert _count_action(entries_after, "owner_paired") == owner_paired_before, (
        "S22-T2: a remote recovery attempt produced an owner_paired audit entry"
    )
    state = stack.panel_state()
    assert "Remote owner" not in json.dumps(state), (
        "S22-T2: a remote recovery attempt created a device in panel state"
    )
    owner_person = _find_person(state, owner["personId"])
    assert owner_person is not None
    assert len(owner_person.get("devices", [])) == 1, owner_person.get("devices")

    relaunch_and_auth(phone)
    nodes_after = wait_lockout_screen(phone, timeout=10.0)
    text_after = lockout_text(nodes_after).lower()
    assert "locked out" in text_after and "mac" in text_after, (
        f"S22-T2: lockout screen lost its reason after relaunch: {text_after!r}"
    )
    assert_chat_gone(nodes_after)


# ---------------------------------------------------------------------------
# S22-T3
# ---------------------------------------------------------------------------


def test_S22_T3_remote_owner_physical_pairing_rejected_403(
    identity_factory,
) -> None:
    stack = identity_factory()
    remote = stack.spawn_shared_gateway(
        {"HORIZON_TEST_CLIENT_ADDR": "203.0.113.7"}
    )

    challenge = stack.issue_challenge()
    for key in ("challengeId", "code", "expiresAt"):
        assert challenge.get(key), (
            f"S22-T3: challenge missing {key!r}: {challenge!r}"
        )

    entries_before = stack.audit_entries()
    assert not any(
        e.get("action") == "owner_paired" for e in entries_before
    ), f"S22-T3: unexpected owner_paired before any pairing: {entries_before!r}"
    state_before = stack.panel_state()
    assert not any(
        p.get("role") == "OWNER" for p in state_before.get("persons", [])
    ), f"S22-T3: unexpected OWNER person before pairing: {state_before!r}"
    challenge_state = state_before.get("ownerPairingChallenge") or {}
    assert challenge_state.get("challengeId") == challenge["challengeId"], (
        f"S22-T3: panel state does not show the issued challenge: "
        f"{challenge_state!r}"
    )

    # Valid challenge from a remote peer is still rejected 403.
    resp = remote.pair_owner_physical(
        challenge, "Remote owner", device_id="remote-device-1"
    )
    assert resp.status_code == 403, (
        f"S22-T3: remote physical pairing with valid challenge expected 403, "
        f"got {resp.status_code}: {resp.text[:400]}"
    )
    detail = _detail(resp)
    assert detail.get("code") == "physical_required", detail
    msg = detail.get("message", "").lower()
    assert "physical access" in msg, detail
    assert "mac" in msg, detail
    assert challenge["code"] not in resp.text, (
        "S22-T3: remote rejection echoed the challenge code"
    )

    # No challenge at all (and a bogus challenge) from remote is also 403.
    empty = remote.gateway_request("POST", "/v1/pairing/owner-physical", json={})
    assert empty.status_code == 403, (
        f"S22-T3: remote physical pairing without challenge expected 403, got "
        f"{empty.status_code}: {empty.text[:400]}"
    )
    bogus = remote.pair_owner_physical(
        {"challengeId": "missing-" + secrets.token_hex(6), "code": "000000"},
        "Remote bogus",
    )
    assert bogus.status_code == 403, (
        f"S22-T3: remote physical pairing with bogus challenge expected 403, "
        f"got {bogus.status_code}: {bogus.text[:400]}"
    )

    # Challenges cannot be obtained or created through the gateway, remote or
    # loopback.
    for target, label in ((remote, "remote gateway"), (stack, "loopback gateway")):
        for method, path in (
            ("POST", "/v1/pairing/owner-physical/challenge"),
            ("GET", "/v1/pairing/owner-physical/challenge"),
            ("GET", "/v1/pairing/owner-pairing/challenge"),
            ("POST", "/v1/pairing/owner-pairing/challenge"),
            ("POST", "/v1/pairing/challenge"),
            ("POST", "/v1/owner/regenerate"),
        ):
            kwargs = {"json": {}} if method == "POST" else {}
            r = target.gateway_request(method, path, **kwargs)
            assert r.status_code in (404, 405), (
                f"S22-T3: {label} {method} {path} expected 404/405, got "
                f"{r.status_code}: {r.text[:300]}"
            )

    entries_after = stack.audit_entries()
    assert not any(
        e.get("action") == "owner_paired" for e in entries_after
    ), "S22-T3: a remote attempt produced an owner_paired audit entry"
    state_after = stack.panel_state()
    assert not any(
        p.get("role") == "OWNER" for p in state_after.get("persons", [])
    ), "S22-T3: a remote attempt created an OWNER person/device"
    assert "Remote owner" not in json.dumps(state_after)
    challenge_still = state_after.get("ownerPairingChallenge") or {}
    assert challenge_still.get("challengeId") == challenge["challengeId"], (
        "S22-T3: panel state no longer shows the challenge after remote attempts"
    )

    # The challenge is still unused: loopback physical pairing with the same
    # challenge succeeds.
    loopback = stack.pair_owner_physical(challenge, "Mac Owner")
    assert loopback.status_code == 201, (
        f"S22-T3: loopback pairing with still-unused challenge expected 201, "
        f"got {loopback.status_code}: {loopback.text[:400]}"
    )
    assert loopback.json().get("role") == "OWNER", loopback.json()


def test_S22_T3_remote_owner_physical_pairing_rejected_403_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Role Test", device_name="Pixel Role")
    body = {
        "code": invite["code"],
        "deviceName": "Pixel Role",
        "role": "OWNER",
    }
    resp = stack.gateway_request("POST", "/v1/invites/redeem", json=body)
    assert resp.status_code in (201, 400, 403), (
        f"S22-T3 contract: role=OWNER invite redeem produced unexpected "
        f"status {resp.status_code}: {resp.text[:400]}"
    )
    if resp.status_code == 201:
        data = resp.json()
        assert data.get("role") == "SECONDARY", (
            f"S22-T3 contract: invite redemption granted non-SECONDARY role: "
            f"{data.get('role')!r}"
        )
        token = data.get("token")
        assert isinstance(token, str) and token, data
        with stack.client(token) as client:
            me = client.get("/v1/identity/me")
        assert me.status_code == 200, me.status_code
        assert me.json().get("role") == "SECONDARY", me.json()
        assert me.json().get("personId") == data.get("personId"), me.json()
        state = stack.panel_state()
        person = _find_person(state, data["personId"])
        assert person is not None, "S22-T3 contract: person missing from panel"
        assert person.get("role") == "SECONDARY", person

    state_final = stack.panel_state()
    owners = [
        p for p in state_final.get("persons", []) if p.get("role") == "OWNER"
    ]
    assert len(owners) == 1, (
        f"S22-T3 contract: invite redemption minted another OWNER: {owners!r}"
    )


# ---------------------------------------------------------------------------
# S22-T4
# ---------------------------------------------------------------------------


def test_S22_T4_physical_pairing_at_mac_issues_new_owner_old_stays_out(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    b = _pair_secondary(stack, "Bea", "Pixel B")

    killed = stack.kill_switch_host()
    assert killed.status_code == 200, (
        f"S22-T4: kill switch expected 200, got {killed.status_code}: "
        f"{killed.text[:400]}"
    )
    assert int(killed.json().get("epoch") or 0) >= 1, killed.json()

    base = int(time.time())
    stack.set_clock(base)
    challenge = stack.issue_challenge()
    for key in ("challengeId", "code", "expiresAt"):
        assert isinstance(challenge.get(key), str) and challenge[key], (
            f"S22-T4: challenge missing {key!r}: {challenge!r}"
        )
    expires = parse_ts(challenge["expiresAt"])
    assert 298.0 <= (expires - base) <= 302.0, (
        f"S22-T4: challenge TTL must be ~300 s; issued={base}, expires={expires}"
    )

    paired = stack.pair_owner_physical(challenge, "New owner phone")
    assert paired.status_code == 201, (
        f"S22-T4: loopback physical pairing expected 201, got "
        f"{paired.status_code}: {paired.text[:400]}"
    )
    new_owner = paired.json()
    assert new_owner.get("role") == "OWNER", new_owner
    assert new_owner.get("personId") == owner["personId"], (
        "S22-T4: physical re-pairing must reuse the existing OWNER person"
    )
    assert new_owner.get("deviceId") != owner["deviceId"], (
        "S22-T4: physical re-pairing reused the old deviceId"
    )
    new_token = new_owner.get("token")
    assert isinstance(new_token, str) and new_token, new_owner
    if "deviceName" in new_owner:
        assert new_owner["deviceName"] == "New owner phone", new_owner

    entries = stack.audit_entries()
    assert _count_action(entries, "owner_paired") >= 2, (
        f"S22-T4: audit missing owner_paired for the new device: {entries!r}"
    )

    state = stack.panel_state()
    old_device = _find_device(state, owner["deviceId"])
    new_device = _find_device(state, new_owner["deviceId"])
    assert old_device is not None, "S22-T4: old owner device missing from state"
    assert new_device is not None, "S22-T4: new owner device missing from state"
    assert old_device.get("status") != "active", (
        f"S22-T4: old owner device still shown active after kill switch: "
        f"{old_device!r}"
    )
    assert old_device.get("status") in ("revoked", "locked_out", "locked"), (
        f"S22-T4: old owner device status not revoked/locked: {old_device!r}"
    )
    assert new_device.get("status") == "active", new_device
    assert new_device.get("name") == "New owner phone", new_device

    with stack.client(new_token) as client:
        me = client.get("/v1/identity/me")
        listed = client.get("/v1/conversations")
        created = client.post(
            "/v1/conversations",
            json={"conversationId": "conv-new-owner", "title": "New owner main"},
        )
    assert me.status_code == 200, f"S22-T4: new owner /v1/identity/me: {me.status_code}"
    me_body = me.json()
    assert me_body.get("role") == "OWNER", me_body
    assert me_body.get("personId") == owner["personId"], me_body
    assert me_body.get("deviceId") == new_owner["deviceId"], me_body
    assert listed.status_code == 200, listed.status_code
    assert created.status_code == 201, (
        f"S22-T4: new owner could not create a conversation: "
        f"{created.status_code}: {created.text[:300]}"
    )

    with stack.client(owner["token"]) as client:
        old_me = client.get("/v1/identity/me")
    _assert_locked_out(old_me, "S22-T4 old owner token")

    with stack.client(b["token"]) as client:
        b_me = client.get("/v1/identity/me")
    _assert_401_wrong_or_locked(b_me, "S22-T4 old secondary token")

    # With an OWNER device at the current epoch, fresh invites can redeem
    # again; the old owner token stays locked out.
    fresh_invite = stack.issue_invite("Fresh", device_name="Pixel Fresh")
    fresh = stack.redeem(fresh_invite["code"], "Pixel Fresh")
    assert fresh.status_code == 201, (
        f"S22-T4: fresh invite after re-pair expected 201, got "
        f"{fresh.status_code}: {fresh.text[:400]}"
    )
    assert fresh.json().get("role") == "SECONDARY", fresh.json()
    with stack.client(owner["token"]) as client:
        old_me_again = client.get("/v1/identity/me")
    _assert_locked_out(old_me_again, "S22-T4 old owner token after fresh invite")

    # Challenge is single-use.
    reused = stack.pair_owner_physical(challenge, "Replay owner")
    assert reused.status_code == 403, (
        f"S22-T4: reusing a consumed challenge expected 403, got "
        f"{reused.status_code}: {reused.text[:400]}"
    )
    reused_detail = _detail(reused)
    assert reused_detail.get("code") == "challenge_invalid", reused_detail

    # Expired challenge -> 410 challenge_expired.
    expiring = stack.issue_challenge()
    exp_expires = parse_ts(expiring["expiresAt"])
    stack.set_clock(exp_expires + 1)
    expired = stack.pair_owner_physical(expiring, "Too late owner")
    assert expired.status_code == 410, (
        f"S22-T4: expired challenge expected 410, got {expired.status_code}: "
        f"{expired.text[:400]}"
    )
    expired_detail = _detail(expired)
    assert expired_detail.get("code") == "challenge_expired", expired_detail

    audit_text = json.dumps(stack.audit_entries())
    gateway_log = stack.gateway_log_text()
    panel_log = stack.panel_log_text()
    for chal, label in ((challenge, "paired challenge"), (expiring, "expiry challenge")):
        code = chal["code"]
        assert code not in audit_text, (
            f"S22-T4: raw {label} code leaked into audit entries"
        )
        assert code not in gateway_log, (
            f"S22-T4: raw {label} code leaked into the gateway log"
        )
        assert code not in panel_log, (
            f"S22-T4: raw {label} code leaked into the panel log"
        )


def test_S22_T4_physical_pairing_at_mac_issues_new_owner_old_stays_out_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    _pair_secondary(stack, "Bea", "Pixel B")
    assert stack.kill_switch_host().status_code == 200
    challenge = stack.issue_challenge()
    paired = stack.pair_owner_physical(challenge, "New owner phone")
    assert paired.status_code == 201, (
        f"S22-T4 contract: physical pairing expected 201, got "
        f"{paired.status_code}: {paired.text[:400]}"
    )
    new_token = paired.json().get("token")
    assert isinstance(new_token, str) and new_token, paired.json()

    stack.restart_gateway()
    with stack.client(new_token) as client:
        me = client.get("/v1/identity/me")
        listed = client.get("/v1/conversations")
    assert me.status_code == 200, (
        f"S22-T4 contract: new owner token lost after restart: "
        f"{me.status_code}: {me.text[:300]}"
    )
    assert me.json().get("role") == "OWNER", me.json()
    assert me.json().get("personId") == owner["personId"], me.json()
    assert listed.status_code == 200, listed.status_code

    with stack.client(owner["token"]) as client:
        old_me = client.get("/v1/identity/me")
    _assert_locked_out(old_me, "S22-T4 contract old owner token after restart")
