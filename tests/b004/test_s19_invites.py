"""S19 — invite codes: issuance, single-use redemption, expiry, revocation."""

from __future__ import annotations

import json
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from helpers.b004_identity import parse_ts


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _find_invite(state: dict, invite_id: str):
    for invite in state.get("invites", []):
        if invite.get("inviteId") == invite_id:
            return invite
    return None


def _detail(resp) -> dict:
    body = resp.json()
    detail = body.get("detail")
    assert isinstance(detail, dict), (
        f"error body must be {{'detail': {{'code','message'}}}}: {body!r}"
    )
    assert isinstance(detail.get("code"), str), detail
    assert isinstance(detail.get("message"), str), detail
    return detail


def test_S19_T1_owner_generates_invite_code_audit_recorded(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    assert owner.get("role") == "OWNER", owner.get("role")
    started = stack.now()
    stack.set_clock(started)

    invite = stack.issue_invite("Tanuja")
    invite_id = invite.get("inviteId")
    code = invite.get("code")
    assert isinstance(invite_id, str) and invite_id.strip(), (
        "S19-T1: missing inviteId in issuance response"
    )
    assert isinstance(code, str) and code.strip(), (
        "S19-T1: missing invite code"
    )
    assert "issuedAt" in invite and "expiresAt" in invite, (
        f"S19-T1: issuance response missing timestamps: keys={sorted(invite)}"
    )
    issued = parse_ts(invite["issuedAt"])
    expires = parse_ts(invite["expiresAt"])
    assert abs((expires - issued) - 3600.0) <= 0.05, (
        f"S19-T1: expiresAt must equal issuedAt + 3600 s "
        f"(issued={issued}, expires={expires}, delta={expires - issued})"
    )

    state = stack.panel_state()
    for key in ("persons", "invites", "audit", "epoch", "ownerPairingChallenge"):
        assert key in state, f"S19-T1: panel state missing key {key!r}"
    state_invite = _find_invite(state, invite_id)
    assert state_invite is not None, (
        f"S19-T1: issued invite {invite_id!r} missing from panel state invites"
    )
    assert state_invite.get("personLabel") == "Tanuja", state_invite

    entries = stack.audit_entries()
    issued_entries = [
        e for e in entries if e.get("action") == "invite_issued"
    ]
    assert issued_entries, (
        f"S19-T1: audit missing invite_issued entry: {entries!r}"
    )
    assert any(
        "Tanuja" in json.dumps(entry) for entry in issued_entries
    ), f"S19-T1: invite_issued audit entry lacks the person label: {issued_entries!r}"
    assert any(
        e.get("action") == "invite_issued" for e in state.get("audit", [])
    ), "S19-T1: panel state audit section lacks invite_issued"
    assert code not in json.dumps(entries), (
        "S19-T1: raw invite code leaked into audit entries"
    )
    assert code not in json.dumps(state), (
        "S19-T1: raw invite code leaked into panel state"
    )

    db_bytes = stack.identity_db_bytes()
    assert code.encode("utf-8") not in db_bytes, (
        "S19-T1: raw invite code present in identity DB file bytes"
    )
    assert stack.scan_for_plaintext(code) == [], (
        f"S19-T1: raw invite code leaked to: {stack.scan_for_plaintext(code)}"
    )


def test_S19_T1_owner_generates_invite_code_audit_recorded_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")

    invited = stack.issue_invite("Tanuja", device_name="Pixel Tanuja")
    state = stack.panel_state()
    assert "Tanuja" in json.dumps(state), (
        "S19-T1 contract: person label missing from panel state"
    )
    assert invited["code"] not in json.dumps(state), (
        "S19-T1 contract: raw invite code present in panel state"
    )

    # A SECONDARY account cannot issue invites via the panel.
    invite_b = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite_b["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    b = redeemed.json()
    with stack.panel_client(token=b["token"]) as panel:
        resp = panel.post(
            "/panel/api/invites", json={"personLabel": "Intruder"}
        )
        assert resp.status_code == 403, (
            f"S19-T1 contract: SECONDARY panel invite issuance must be 403, "
            f"got {resp.status_code}"
        )
    with stack.client(b["token"]) as gw:
        resp_gw = gw.post(
            "/v1/admin/invites", json={"personLabel": "Intruder"}
        )
        assert resp_gw.status_code in (403, 404, 405), (
            "S19-T1 contract: gateway must not let a SECONDARY issue invites, "
            f"got {resp_gw.status_code}"
        )
    assert owner.get("role") == "OWNER"


def test_S19_T2_redeem_code_once_second_attempt_410(identity_factory) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Tanuja", device_name="Pixel B")
    code = invite["code"]

    first = stack.redeem(code, "Pixel B")
    assert first.status_code == 201, (
        f"S19-T2: first redemption expected 201, got {first.status_code}"
    )
    body = first.json()
    assert body.get("role") == "SECONDARY", body.get("role")
    assert isinstance(body.get("personId"), str) and body["personId"]
    assert isinstance(body.get("deviceId"), str) and body["deviceId"]
    assert isinstance(body.get("token"), str) and body["token"]
    token = body["token"]
    assert body.get("deviceName") == "Pixel B", body.get("deviceName")

    with stack.client(token) as client:
        me = client.get("/v1/identity/me")
    assert me.status_code == 200, me.status_code
    me_body = me.json()
    assert me_body.get("role") == "SECONDARY", me_body.get("role")
    assert me_body.get("personId") == body["personId"], me_body
    assert me_body.get("deviceId") == body["deviceId"], me_body

    second = stack.redeem(code, "Pixel C")
    assert second.status_code == 410, (
        f"S19-T2: second redemption expected 410, got {second.status_code}"
    )
    detail = _detail(second)
    assert detail.get("code") == "invite_used", detail
    message = detail.get("message", "")
    assert "used" in message.lower(), (
        f"S19-T2: message must explain the code was used: {message!r}"
    )
    assert len(message.split()) >= 3, (
        f"S19-T2: message must be a plain-language sentence: {message!r}"
    )

    entries = stack.audit_entries()
    actions = [entry.get("action") for entry in entries]
    assert "invite_redeemed" in actions, (
        f"S19-T2: audit missing invite_redeemed: {actions!r}"
    )
    assert "device_paired" in actions, (
        f"S19-T2: audit missing device_paired: {actions!r}"
    )
    audit_text = json.dumps(entries)
    assert code not in audit_text, "S19-T2: raw invite code in audit"
    assert token not in audit_text, "S19-T2: raw device token in audit"

    db_bytes = stack.identity_db_bytes()
    assert code.encode("utf-8") not in db_bytes, (
        "S19-T2: raw invite code present in identity DB bytes"
    )
    assert token.encode("utf-8") not in db_bytes, (
        "S19-T2: raw device token present in identity DB bytes"
    )

    requests_text = _read_text(stack.requests_path)
    assert code not in requests_text, "S19-T2: raw invite code in requests.jsonl"
    assert token not in requests_text, "S19-T2: raw token in requests.jsonl"

    gateway_log = stack.gateway_log_text()
    assert code not in gateway_log, "S19-T2: raw invite code in gateway log"
    assert token not in gateway_log, "S19-T2: raw token in gateway log"

    state_text = json.dumps(stack.panel_state())
    html = stack.panel_html()
    assert code not in state_text, "S19-T2: raw invite code in panel state"
    assert token not in state_text, "S19-T2: raw token in panel state"
    assert code not in html, "S19-T2: raw invite code in panel HTML"
    assert token not in html, "S19-T2: raw token in panel HTML"

    assert stack.scan_for_plaintext(code) == [], (
        f"S19-T2: raw invite code leaked to: "
        f"{stack.scan_for_plaintext(code)}"
    )
    assert stack.scan_for_plaintext(token) == [], (
        f"S19-T2: raw device token leaked to: "
        f"{stack.scan_for_plaintext(token)}"
    )


def test_S19_T2_redeem_code_once_second_attempt_410_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Concurrent", device_name="Pixel C")
    code = invite["code"]

    barrier = threading.Barrier(2)

    def attempt(index: int):
        barrier.wait(timeout=10)
        return stack.redeem(code, f"Pixel Concurrent {index}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    statuses = sorted(r.status_code for r in results)
    assert statuses == [201, 410], (
        f"S19-T2 contract: concurrent double redeem must yield one 201 and "
        f"one 410, got {statuses}"
    )
    error_resp = [r for r in results if r.status_code == 410][0]
    detail = _detail(error_resp)
    assert detail.get("code") == "invite_used", detail
    assert "used" in detail.get("message", "").lower(), detail

    entries = stack.audit_entries()
    redeemed = [
        e for e in entries if e.get("action") == "invite_redeemed"
    ]
    assert len(redeemed) == 1, (
        f"S19-T2 contract: expected exactly one invite_redeemed audit entry, "
        f"got {len(redeemed)}"
    )
    state = stack.panel_state()
    secondaries = [
        p for p in state.get("persons", []) if p.get("role") == "SECONDARY"
    ]
    assert len(secondaries) == 1, (
        f"S19-T2 contract: expected one secondary person, got {secondaries!r}"
    )

    unknown = "unknown-" + secrets.token_hex(12)
    unknown_resp = stack.redeem(unknown, "Pixel Unknown")
    assert unknown_resp.status_code == 410, unknown_resp.status_code
    unknown_detail = _detail(unknown_resp)
    assert unknown_detail.get("code") == "invite_invalid", unknown_detail
    assert "invalid" in unknown_detail.get("message", "").lower(), unknown_detail
    assert unknown not in unknown_resp.text, (
        "S19-T2 contract: unknown-code error echoed the submitted code"
    )


def test_S19_T3_expired_invite_rejected_410_plain_language(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    stack.set_clock(stack.now())
    invite = stack.issue_invite("Expiry", device_name="Pixel Exp")
    issued = parse_ts(invite["issuedAt"])
    expires = parse_ts(invite["expiresAt"])
    assert abs((expires - issued) - 3600.0) <= 0.05, (issued, expires)

    stack.set_clock(issued + 3601)
    resp = stack.redeem(invite["code"], "Pixel Exp")
    assert resp.status_code == 410, (
        f"S19-T3: expired invite expected 410, got {resp.status_code}"
    )
    detail = _detail(resp)
    assert detail.get("code") == "invite_expired", detail
    message = detail.get("message", "")
    low = message.lower()
    assert "expired" in low, (
        f"S19-T3: message must state the invite expired: {message!r}"
    )
    assert ("owner" in low) or ("new code" in low) or ("ask" in low), (
        f"S19-T3: message must tell the user to ask the owner for a new code: "
        f"{message!r}"
    )
    assert len(message.split()) >= 3, (
        f"S19-T3: message must be plain language: {message!r}"
    )


def test_S19_T3_expired_invite_rejected_410_plain_language_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    stack.set_clock(stack.now())

    invite_3599 = stack.issue_invite("Boundary 3599", device_name="Pixel A")
    invite_3600 = stack.issue_invite("Boundary 3600", device_name="Pixel B")
    invite_3601 = stack.issue_invite("Boundary 3601", device_name="Pixel C")

    stack.set_clock(parse_ts(invite_3599["issuedAt"]) + 3599)
    r_ok = stack.redeem(invite_3599["code"], "Pixel A")
    assert r_ok.status_code == 201, (
        f"S19-T3 contract: issuedAt+3599 must still be valid, got "
        f"{r_ok.status_code}"
    )

    stack.set_clock(parse_ts(invite_3600["issuedAt"]) + 3600)
    r_exact = stack.redeem(invite_3600["code"], "Pixel B")
    assert r_exact.status_code == 410, (
        f"S19-T3 contract: issuedAt+3600 must be expired, got "
        f"{r_exact.status_code}"
    )
    assert _detail(r_exact).get("code") == "invite_expired", _detail(r_exact)

    stack.set_clock(parse_ts(invite_3601["issuedAt"]) + 3601)
    r_after = stack.redeem(invite_3601["code"], "Pixel C")
    assert r_after.status_code == 410, (
        f"S19-T3 contract: issuedAt+3601 must be expired, got "
        f"{r_after.status_code}"
    )
    assert _detail(r_after).get("code") == "invite_expired", _detail(r_after)

    fresh = stack.issue_invite("Fresh", device_name="Pixel Fresh")
    fresh_issued = parse_ts(fresh["issuedAt"])
    stack.set_clock(fresh_issued + 1)
    r_fresh = stack.redeem(fresh["code"], "Pixel Fresh")
    assert r_fresh.status_code == 201, (
        f"S19-T3 contract: a fresh invite issued at the new clock must still "
        f"redeem, got {r_fresh.status_code}"
    )


def test_S19_T4_revoked_invite_rejected_410(identity_factory) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Revoked", device_name="Pixel R")

    revoked = stack.revoke_invite(invite["inviteId"])
    assert revoked.status_code == 200, (
        f"S19-T4: invite revoke expected 200, got {revoked.status_code}"
    )
    revoke_body = revoked.json()
    assert revoke_body.get("status") == "revoked", revoke_body
    assert revoke_body.get("revokedAt"), revoke_body
    if "inviteId" in revoke_body:
        assert revoke_body["inviteId"] == invite["inviteId"], revoke_body

    entries = stack.audit_entries()
    actions = [entry.get("action") for entry in entries]
    assert "invite_revoked" in actions, (
        f"S19-T4: audit missing invite_revoked: {actions!r}"
    )
    assert invite["code"] not in json.dumps(entries), (
        "S19-T4: raw invite code leaked into audit"
    )

    state = stack.panel_state()
    state_invite = _find_invite(state, invite["inviteId"])
    assert state_invite is not None, "S19-T4: invite missing from panel state"
    assert state_invite.get("status") == "revoked", state_invite

    resp = stack.redeem(invite["code"], "Pixel R")
    assert resp.status_code == 410, (
        f"S19-T4: revoked invite expected 410, got {resp.status_code}"
    )
    detail = _detail(resp)
    assert detail.get("code") == "invite_revoked", detail
    assert "revoked" in detail.get("message", "").lower(), detail


def test_S19_T4_revoked_invite_rejected_410_contract(identity_factory) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Revoked Forever", device_name="Pixel RF")
    revoked = stack.revoke_invite(invite["inviteId"])
    assert revoked.status_code == 200, revoked.status_code

    issued = parse_ts(invite["issuedAt"])
    stack.set_clock(issued + 7200)
    r_late = stack.redeem(invite["code"], "Pixel RF")
    assert r_late.status_code == 410, (
        f"S19-T4 contract: revoked code must stay dead after clock advance, "
        f"got {r_late.status_code}"
    )
    detail_late = _detail(r_late)
    assert detail_late.get("code") in (
        "invite_revoked",
        "invite_expired",
    ), detail_late

    stack.restart_gateway()
    r_restart = stack.redeem(invite["code"], "Pixel RF")
    assert r_restart.status_code == 410, (
        f"S19-T4 contract: revoked code must stay dead after restart, got "
        f"{r_restart.status_code}"
    )
    detail_restart = _detail(r_restart)
    assert detail_restart.get("code") in (
        "invite_revoked",
        "invite_expired",
    ), detail_restart
    state_invite = _find_invite(stack.panel_state(), invite["inviteId"])
    assert state_invite is not None and state_invite.get("status") == "revoked"
    assert any(
        e.get("action") == "invite_revoked"
        for e in stack.audit_entries()
    ), "S19-T4 contract: invite_revoked audit entry lost across restart"
