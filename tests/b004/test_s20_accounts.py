"""S20 — accounts: distinct secondaries, single identity per device, scoping."""

from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone

import httpx

from helpers.b003_ui import (
    SEAM_PAIR,
    broadcast_seam,
    has_desc,
    wait_nodes,
)
from helpers.b004_ui import (
    assert_no_account_switch,
    boot_identity_app,
    current_identity,
    dump_nodes,
    wait_identity_tag,
)


def _identity_me(stack, token: str) -> dict:
    with stack.client(token) as client:
        resp = client.get("/v1/identity/me")
    assert resp.status_code == 200, (
        f"GET /v1/identity/me expected 200, got {resp.status_code}"
    )
    body = resp.json()
    assert isinstance(body, dict), body
    return body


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


def _message_body(text: str, key: str) -> dict:
    return {
        "clientMsgId": key,
        "text": text,
        "queuedAt": datetime.now(timezone.utc).isoformat(),
    }


def test_S20_T1_redeem_creates_distinct_secondary_account(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    owner_me = _identity_me(stack, owner["token"])
    assert owner_me.get("role") == "OWNER", owner_me.get("role")
    assert owner_me.get("personId") == owner["personId"], owner_me.get("personId")
    assert owner_me.get("deviceId") == owner["deviceId"], owner_me.get("deviceId")
    assert owner_me.get("displayName"), owner_me.get("displayName")

    state_before = stack.panel_state()
    owner_person = next(
        (
            p
            for p in state_before.get("persons", [])
            if p.get("personId") == owner["personId"]
        ),
        None,
    )
    assert owner_person is not None, "S20-T1: owner person missing from panel state"
    assert any(
        d.get("deviceId") == owner["deviceId"]
        for d in owner_person.get("devices", [])
    ), "S20-T1: owner device missing from panel state"

    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, (
        f"S20-T1: invite redeem expected 201, got {redeemed.status_code}"
    )
    secondary = redeemed.json()
    assert secondary.get("role") == "SECONDARY", secondary.get("role")
    assert secondary.get("personId") != owner["personId"], (
        "S20-T1: secondary account reused the owner's personId"
    )
    assert secondary.get("deviceId") != owner["deviceId"], (
        "S20-T1: secondary account reused the owner's deviceId"
    )
    assert secondary.get("token") != owner["token"], (
        "S20-T1: secondary account reused the owner's token"
    )

    owner_me_again = _identity_me(stack, owner["token"])
    assert owner_me_again.get("role") == "OWNER"
    secondary_me = _identity_me(stack, secondary["token"])
    assert secondary_me.get("role") == "SECONDARY", secondary_me.get("role")
    assert secondary_me.get("personId") == secondary["personId"]
    assert secondary_me.get("deviceId") == secondary["deviceId"]

    state = stack.panel_state()
    persons = {p.get("personId"): p for p in state.get("persons", [])}
    assert owner["personId"] in persons, "S20-T1: owner missing from panel state"
    assert secondary["personId"] in persons, (
        "S20-T1: secondary missing from panel state"
    )
    assert persons[owner["personId"]].get("role") == "OWNER"
    assert persons[secondary["personId"]].get("role") == "SECONDARY"
    owner_devices = persons[owner["personId"]].get("devices", [])
    b_devices = persons[secondary["personId"]].get("devices", [])
    assert any(
        d.get("deviceId") == owner["deviceId"]
        and d.get("name") == "Owner phone"
        and d.get("status") == "active"
        for d in owner_devices
    ), owner_devices
    assert any(
        d.get("deviceId") == secondary["deviceId"]
        and d.get("name") == "Pixel B"
        and d.get("status") == "active"
        for d in b_devices
    ), b_devices


def test_S20_T1_redeem_creates_distinct_secondary_account_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")

    # D1: the legacy shared bearer is killed immediately under /v1.
    for path in ("/v1/health", "/v1/conversations", "/v1/identity/me"):
        with stack.client(stack.legacy_bearer) as client:
            resp = client.get(path)
        assert resp.status_code == 401, (
            f"S20-T1 contract: legacy shared bearer must be 401 on {path}, "
            f"got {resp.status_code}"
        )
        assert "bearer" in (
            resp.headers.get("www-authenticate", "").lower()
        ), f"S20-T1 contract: missing WWW-Authenticate on {path}"
        detail = resp.json().get("detail")
        assert isinstance(detail, dict), detail
        assert detail.get("code") == "unauthorized", detail
        assert isinstance(detail.get("message"), str) and detail["message"]

    # An invite can never grant OWNER, even if the body asks for it.
    invite = stack.issue_invite("Role Test", device_name="Pixel Role")
    body = {
        "code": invite["code"],
        "deviceName": "Pixel Role",
        "role": "OWNER",
    }
    with httpx.Client(
        verify=False,
        trust_env=False,
        base_url=stack.base_url,
        timeout=15.0,
    ) as client:
        resp = client.post("/v1/invites/redeem", json=body)
    assert resp.status_code in (201, 400, 403, 422), (
        f"S20-T1 contract: role=OWNER invite redeem produced unexpected "
        f"status {resp.status_code}"
    )
    if resp.status_code == 201:
        data = resp.json()
        assert data.get("role") == "SECONDARY", (
            "S20-T1 contract: invite redemption granted non-SECONDARY role: "
            f"{data.get('role')!r}"
        )
        token = data.get("token")
        assert isinstance(token, str) and token
        me = _identity_me(stack, token)
        assert me.get("role") == "SECONDARY", me.get("role")


def test_S20_T2_two_active_accounts_on_one_device_rejected(
    phone, repo_root, identity_factory
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    secondary = redeemed.json()
    _create_conversation(stack, secondary["token"], "conv-1", "B main")

    boot_identity_app(phone, repo_root, stack, secondary["token"])
    nodes = wait_identity_tag(phone, secondary["personId"], timeout=10.0)
    nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, "horizon_role_secondary")
        and has_desc(ns, "horizon_chat_screen"),
        timeout=10.0,
        description="secondary role tag and chat screen",
    )
    assert has_desc(nodes, f"horizon_identity_{secondary['personId']}"), (
        "S20-T2: secondary identity tag missing on chat screen"
    )
    assert has_desc(nodes, "horizon_role_secondary"), (
        "S20-T2: horizon_role_secondary tag missing on chat screen"
    )
    assert not has_desc(nodes, "horizon_role_owner"), (
        "S20-T2: secondary session exposed the owner role tag"
    )
    assert_no_account_switch(nodes)
    identity = current_identity(phone)
    assert identity.get("personId") == secondary["personId"], identity
    assert identity.get("role") == "SECONDARY", identity

    # Attempt to switch the same device to the OWNER account via the PAIR seam.
    broadcast_seam(
        phone,
        SEAM_PAIR,
        {"baseUrl": stack.base_url, "token": owner["token"]},
        timeout=30,
    )
    time.sleep(0.8)
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        current = dump_nodes(phone)
        assert has_desc(
            current, f"horizon_identity_{secondary['personId']}"
        ), "S20-T2: app lost the secondary identity tag after PAIR switch"
        assert not has_desc(
            current, f"horizon_identity_{owner['personId']}"
        ), "S20-T2: app switched to a second active account on one device"
        assert has_desc(current, "horizon_chat_screen"), (
            "S20-T2: app left the chat screen after rejected PAIR switch"
        )
        assert_no_account_switch(current)
        time.sleep(0.4)

    final_nodes = wait_nodes(
        phone,
        lambda ns: has_desc(ns, f"horizon_identity_{secondary['personId']}")
        and has_desc(ns, "horizon_chat_screen"),
        timeout=10.0,
        description="secondary identity retained after rejected switch",
    )
    assert not has_desc(final_nodes, f"horizon_identity_{owner['personId']}"), (
        "S20-T2: owner identity tag appeared on secondary-device session"
    )
    assert_no_account_switch(final_nodes)

    still_valid = _identity_me(stack, secondary["token"])
    assert still_valid.get("personId") == secondary["personId"]
    assert still_valid.get("role") == "SECONDARY"


def test_S20_T2_two_active_accounts_on_one_device_rejected_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    stack.pair_owner("Owner phone")
    invite_b = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite_b["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    b = redeemed.json()
    assert b.get("deviceId")

    invite_c = stack.issue_invite("Other", device_name="Pixel Other")
    conflict = stack.redeem(
        invite_c["code"], "Pixel Other", device_id=b["deviceId"]
    )
    assert conflict.status_code == 409, (
        f"S20-T2 contract: rebinding an existing deviceId expected 409, got "
        f"{conflict.status_code}"
    )
    detail = conflict.json().get("detail")
    assert isinstance(detail, dict), detail
    assert detail.get("code") == "device_already_bound", detail
    assert isinstance(detail.get("message"), str) and detail["message"]

    me = _identity_me(stack, b["token"])
    assert me.get("personId") == b["personId"], (
        "S20-T2 contract: existing device identity changed after rejected bind"
    )
    assert me.get("deviceId") == b["deviceId"]
    assert me.get("role") == "SECONDARY"


def test_S20_T3_cross_person_conversation_scoped_403_404(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    b = redeemed.json()

    owner_title = "OwnerPrivateTitle_" + secrets.token_hex(6)
    owner_text = "OwnerPrivateText_" + secrets.token_hex(6)
    b_title = "BPrivateTitle_" + secrets.token_hex(6)
    _create_conversation(stack, owner["token"], "conv-own", owner_title)
    _create_conversation(stack, b["token"], "conv-b", b_title)

    key = "msg-own-" + secrets.token_hex(6)
    with stack.client(owner["token"]) as client:
        sent = client.post(
            "/v1/conversations/conv-own/messages",
            json=_message_body(owner_text, key),
            headers={"Idempotency-Key": key},
        )
    assert sent.status_code == 202, sent.status_code

    with stack.client(b["token"]) as client:
        listed_b = client.get("/v1/conversations")
    assert listed_b.status_code == 200, listed_b.status_code
    cids_b = [
        c.get("conversationId")
        for c in listed_b.json().get("conversations", [])
    ]
    assert "conv-b" in cids_b, cids_b
    assert "conv-own" not in cids_b, (
        "S20-T3: secondary saw another person's conversation in its list"
    )
    assert owner_title not in listed_b.text, (
        "S20-T3: conversation list leaked another person's title"
    )
    assert owner_text not in listed_b.text

    with stack.client(owner["token"]) as client:
        listed_o = client.get("/v1/conversations")
    assert listed_o.status_code == 200, listed_o.status_code
    cids_o = [
        c.get("conversationId")
        for c in listed_o.json().get("conversations", [])
    ]
    assert "conv-own" in cids_o, cids_o
    assert "conv-b" not in cids_o, (
        "S20-T3: owner saw another person's conversation in its list"
    )
    assert b_title not in listed_o.text, (
        "S20-T3: owner conversation list leaked another person's title"
    )

    with stack.client(b["token"]) as client:
        own_snapshot = client.get("/v1/conversations/conv-b")
    assert own_snapshot.status_code == 200, own_snapshot.status_code
    assert own_snapshot.json().get("personId") == b["personId"], (
        "S20-T3: own snapshot missing stamped personId"
    )

    with stack.client(b["token"]) as client:
        cross_snapshot = client.get("/v1/conversations/conv-own")
        assert cross_snapshot.status_code in (403, 404), (
            f"S20-T3: cross-person snapshot expected 403/404, got "
            f"{cross_snapshot.status_code}"
        )
        assert owner_title not in cross_snapshot.text
        assert owner_text not in cross_snapshot.text

        msg_key = "cross-msg-" + secrets.token_hex(6)
        cross_message = client.post(
            "/v1/conversations/conv-own/messages",
            json=_message_body("intrusion", msg_key),
            headers={"Idempotency-Key": msg_key},
        )
        assert cross_message.status_code in (403, 404), (
            f"S20-T3: cross-person message expected 403/404, got "
            f"{cross_message.status_code}"
        )
        assert owner_title not in cross_message.text
        assert owner_text not in cross_message.text

        prompt_key = "cross-prompt-" + secrets.token_hex(6)
        cross_prompt = client.post(
            "/v1/conversations/conv-own/prompts/p1/responses",
            json={
                "clientMsgId": prompt_key,
                "promptRevision": 1,
                "answer": {"kind": "decision", "decision": "approve"},
            },
            headers={"Idempotency-Key": prompt_key},
        )
        assert cross_prompt.status_code in (403, 404), (
            f"S20-T3: cross-person prompt response expected 403/404, got "
            f"{cross_prompt.status_code}"
        )
        assert owner_title not in cross_prompt.text
        assert owner_text not in cross_prompt.text

        cross_sync = client.get("/v1/conversations/conv-own/sync")
        assert cross_sync.status_code in (403, 404), (
            f"S20-T3: cross-person /sync expected 403/404, got "
            f"{cross_sync.status_code}"
        )
        assert owner_title not in cross_sync.text
        assert owner_text not in cross_sync.text

    reader = stack.open_sse("conv-own", b["token"])
    try:
        status = reader.wait_opened(timeout=5.0)
        assert status in (403, 404), (
            f"S20-T3: cross-person SSE expected 403/404, got {status}"
        )
        assert owner_title not in reader.body_text
        assert owner_text not in reader.body_text
    finally:
        reader.close()

    with stack.client(owner["token"]) as client:
        owner_cross = client.get("/v1/conversations/conv-b")
    assert owner_cross.status_code in (403, 404), (
        f"S20-T3: owner reading another person's conversation expected "
        f"403/404, got {owner_cross.status_code}"
    )
    assert b_title not in owner_cross.text, (
        "S20-T3: cross-person response leaked the conversation title"
    )


def test_S20_T3_cross_person_conversation_scoped_403_404_contract(
    identity_factory,
) -> None:
    stack = identity_factory()
    owner = stack.pair_owner("Owner phone")
    invite = stack.issue_invite("Bea", device_name="Pixel B")
    redeemed = stack.redeem(invite["code"], "Pixel B")
    assert redeemed.status_code == 201, redeemed.status_code
    b = redeemed.json()
    owner_title = "OwnerTitle_" + secrets.token_hex(6)
    b_title = "BTitle_" + secrets.token_hex(6)
    _create_conversation(stack, owner["token"], "conv-own", owner_title)
    _create_conversation(stack, b["token"], "conv-b", b_title)

    # Cross-person secret prompt endpoints are scoped too.
    with stack.client(b["token"]) as client:
        secret_post = client.post(
            "/v1/conversations/conv-own/secret-prompts/p1/response",
            json={"clientMsgId": "sp-" + secrets.token_hex(4), "value": "x"},
        )
        assert secret_post.status_code in (403, 404), (
            f"S20-T3 contract: cross-person secret response expected 403/404, "
            f"got {secret_post.status_code}"
        )
        assert owner_title not in secret_post.text
        secret_delete = client.delete(
            "/v1/conversations/conv-own/secret-prompts/p1"
        )
        assert secret_delete.status_code in (403, 404), (
            f"S20-T3 contract: cross-person secret dismiss expected 403/404, "
            f"got {secret_delete.status_code}"
        )
        assert owner_title not in secret_delete.text

    # SSE subscription is scoped by person in both directions.
    reader_b = stack.open_sse("conv-own", b["token"])
    try:
        status_b = reader_b.wait_opened(timeout=5.0)
        assert status_b in (403, 404, 401), (
            f"S20-T3 contract: B SSE on owner conv got {status_b}"
        )
        assert status_b != 200
        assert owner_title not in reader_b.body_text
    finally:
        reader_b.close()

    reader_o = stack.open_sse("conv-b", owner["token"])
    try:
        status_o = reader_o.wait_opened(timeout=5.0)
        assert status_o in (403, 404, 401), (
            f"S20-T3 contract: owner SSE on B conv got {status_o}"
        )
        assert status_o != 200
        assert b_title not in reader_o.body_text
    finally:
        reader_o.close()
