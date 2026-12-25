"""B005 pending-notification fixture builders and gateway wrapper.

Story/Feature F05 (S24/S25, R-028..R-032).  Everything here is additive on
top of the immutable B003/B004 harness: the real gateway is spawned as a
subprocess via :class:`helpers.b004_identity.IdentityStack` (never imported
in-process), and the B005 fixture adds prompt/secret turns that open pending
items with deterministic canary text.

Default gateway env applied by the B005 factory (overridable per test):

* ``HORIZON_FOLLOWUP_INTERVAL_SECONDS=10`` (gateway default is 180)
* ``HORIZON_SSE_HEARTBEAT_SECONDS=0.2``
* ``HORIZON_SECRET_TTL_SECONDS=120``
"""

from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .adb_utils import HarnessError
from .b003_fixtures import (
    approval_surface,
    fixture,
    form_surface,
    secret_prompt,
    surface_commit,
    text_delta,
    turn,
    turn_complete,
)
from .b004_identity import IdentityStack, SseReader

__all__ = [
    "B005_DEFAULT_ENV",
    "CONV_TITLE_CANARY",
    "DEFAULT_CONVERSATIONS",
    "DEFAULT_PROMPTS",
    "FORM_FIELD_CANARY",
    "FORM_TITLE_CANARY",
    "APPROVAL_C2_TITLE_CANARY",
    "APPROVAL_C2_DETAIL_CANARY",
    "APPROVAL_DETAIL_CANARY",
    "APPROVAL_FALLBACK_CANARY",
    "APPROVAL_TITLE_CANARY",
    "MARKER_TEXT",
    "PendingStack",
    "S2_DETAIL",
    "S2_TITLE",
    "S3_DETAIL",
    "S3_TITLE",
    "SECRET_DETAIL_CANARY",
    "SECRET_TITLE_CANARY",
    "T3_DETAIL_CANARY",
    "T3_TITLE_CANARY",
    "T4_DETAIL_CANARY",
    "T4_TITLE_CANARY",
    "TRIGGER_APPROVAL_C1",
    "TRIGGER_APPROVAL_C2",
    "TRIGGER_FORM_C1",
    "TRIGGER_MARKER",
    "TRIGGER_S2",
    "TRIGGER_S3",
    "TRIGGER_SECRET_C1",
    "TRIGGER_T3",
    "TRIGGER_T4",
    "b005_fixture",
]

# ---------------------------------------------------------------------------
# Frozen env defaults for B005 stacks
# ---------------------------------------------------------------------------

B005_DEFAULT_ENV = {
    "HORIZON_FOLLOWUP_INTERVAL_SECONDS": "10",
    "HORIZON_SSE_HEARTBEAT_SECONDS": "0.2",
    "HORIZON_SECRET_TTL_SECONDS": "120",
}

# ---------------------------------------------------------------------------
# Canaries + trigger names (frozen for S24/S25)
# ---------------------------------------------------------------------------

CONV_TITLE_CANARY = "CANARY-TITLE-conv2"
APPROVAL_TITLE_CANARY = "CANARY-TITLE-approval-c1"
APPROVAL_DETAIL_CANARY = "CANARY-DETAIL-approval-c1"
APPROVAL_FALLBACK_CANARY = "CANARY-FALLBACK-approval"
APPROVAL_C2_TITLE_CANARY = "CANARY-TITLE-approval-c2"
APPROVAL_C2_DETAIL_CANARY = "CANARY-DETAIL-approval-c2"
FORM_TITLE_CANARY = "CANARY-TITLE-form-c1"
FORM_FIELD_CANARY = "CANARY-DETAIL-form-field"
SECRET_TITLE_CANARY = "CANARY-TITLE-secret-c1"
SECRET_DETAIL_CANARY = "CANARY-DETAIL-secret-c1"
T3_TITLE_CANARY = "CANARY-TITLE-t3"
T3_DETAIL_CANARY = "CANARY-DETAIL-t3"
T4_TITLE_CANARY = "CANARY-TITLE-t4"
T4_DETAIL_CANARY = "CANARY-DETAIL-t4"
MARKER_TEXT = "CANARY-MARKER-conv-1"

TRIGGER_APPROVAL_C1 = "raise_approval_c1"
TRIGGER_APPROVAL_C2 = "raise_approval_c2"
TRIGGER_FORM_C1 = "raise_form_c1"
TRIGGER_SECRET_C1 = "raise_secret_c1"
TRIGGER_T3 = "raise_t3"
TRIGGER_T4 = "raise_t4"
TRIGGER_S2 = "raise_s2"
TRIGGER_S3 = "raise_s3"
TRIGGER_MARKER = "plain_marker"

S2_TITLE = "Approve S2 action?"
S2_DETAIL = "S2 details"
S3_TITLE = "Approve S3 action?"
S3_DETAIL = "S3 details"

DEFAULT_CONVERSATIONS = [
    {"conversationId": "conv-1", "title": "Main"},
    {"conversationId": "conv-2", "title": CONV_TITLE_CANARY},
    {"conversationId": "conv-3", "title": "Third"},
]

DEFAULT_PROMPTS = {
    "p-approval-c1": {"kind": "approval", "revision": 1},
    "p-approval-c2": {"kind": "approval", "revision": 1},
    "p-form-c1": {"kind": "form", "revision": 1},
    "p-secret-c1": {"kind": "secret", "revision": 1},
    "p-t3": {"kind": "approval", "revision": 1},
    "p-t4": {"kind": "approval", "revision": 1},
    "p-s2": {"kind": "approval", "revision": 1},
    "p-s3": {"kind": "approval", "revision": 1},
}


# ---------------------------------------------------------------------------
# Fixture builder
# ---------------------------------------------------------------------------


def _approval_turn(
    trigger: str,
    turn_id: str,
    sid: str,
    prompt_id: str,
    title: str,
    details: str,
) -> dict:
    return turn(
        trigger,
        [
            surface_commit(
                sid,
                approval_surface(
                    sid,
                    prompt_id=prompt_id,
                    title=title,
                    details=details,
                    fallback_text=APPROVAL_FALLBACK_CANARY,
                    revision=1,
                ),
                1,
            ),
            turn_complete(),
        ],
        turn_id,
        message_id=f"msg-{turn_id}",
    )


def b005_fixture(
    extra_turns: Optional[list] = None,
    extra_prompts: Optional[dict] = None,
    conversations: Optional[list] = None,
) -> dict:
    """Build the frozen B005 fixture (all S24/S25 triggers).

    The default ``conversations`` list is inert in the B004-based harness
    (entries without ``personId`` are not auto-created); tests create the
    conversations they need through ``POST /v1/conversations`` using the owner
    token.  The list documents the canonical ``conv-1``/``conv-2``/``conv-3``
    ids and keeps the conversation-title canary available.
    """
    turns = [
        _approval_turn(
            TRIGGER_APPROVAL_C1,
            "turn-approval-c1",
            "s-approval-c1",
            "p-approval-c1",
            APPROVAL_TITLE_CANARY,
            APPROVAL_DETAIL_CANARY,
        ),
        turn(
            TRIGGER_FORM_C1,
            [
                surface_commit(
                    "s-form-c1",
                    form_surface(
                        "s-form-c1",
                        fields=[
                            {
                                "id": "name",
                                "label": FORM_FIELD_CANARY,
                                "type": "text",
                                "required": True,
                            }
                        ],
                        title=FORM_TITLE_CANARY,
                        prompt_id="p-form-c1",
                        revision=1,
                    ),
                    1,
                ),
                turn_complete(),
            ],
            "turn-form-c1",
            message_id="msg-turn-form-c1",
        ),
        _approval_turn(
            TRIGGER_APPROVAL_C2,
            "turn-approval-c2",
            "s-approval-c2",
            "p-approval-c2",
            APPROVAL_C2_TITLE_CANARY,
            APPROVAL_C2_DETAIL_CANARY,
        ),
        turn(
            TRIGGER_SECRET_C1,
            [
                secret_prompt(
                    "p-secret-c1",
                    "s-secret-c1",
                    title=SECRET_TITLE_CANARY,
                    description=SECRET_DETAIL_CANARY,
                ),
                turn_complete(),
            ],
            "turn-secret-c1",
            message_id="msg-turn-secret-c1",
        ),
        _approval_turn(
            TRIGGER_T3,
            "turn-t3",
            "s-t3",
            "p-t3",
            T3_TITLE_CANARY,
            T3_DETAIL_CANARY,
        ),
        _approval_turn(
            TRIGGER_T4,
            "turn-t4",
            "s-t4",
            "p-t4",
            T4_TITLE_CANARY,
            T4_DETAIL_CANARY,
        ),
        _approval_turn(
            TRIGGER_S2,
            "turn-s2",
            "s2",
            "p-s2",
            S2_TITLE,
            S2_DETAIL,
        ),
        _approval_turn(
            TRIGGER_S3,
            "turn-s3",
            "s3",
            "p-s3",
            S3_TITLE,
            S3_DETAIL,
        ),
        turn(
            TRIGGER_MARKER,
            [text_delta(MARKER_TEXT), turn_complete()],
            "turn-marker",
            message_id="msg-turn-marker",
        ),
    ]
    if extra_turns:
        turns.extend(dict(t) for t in extra_turns)
    prompts = dict(DEFAULT_PROMPTS)
    if extra_prompts:
        prompts.update(extra_prompts)
    convs = (
        [dict(c) for c in DEFAULT_CONVERSATIONS]
        if conversations is None
        else [dict(c) for c in conversations]
    )
    return fixture(conversations=convs, turns=turns, prompts=prompts)


# ---------------------------------------------------------------------------
# PendingStack: IdentityStack + B005 API helpers
# ---------------------------------------------------------------------------


class PendingStack(IdentityStack):
    """IdentityStack with the additive B005 gateway API helpers."""

    # -- API helpers --------------------------------------------------------

    def create_conversation(self, token: str, cid: str, title: str) -> dict:
        resp = self.gateway_request(
            "POST",
            "/v1/conversations",
            token=token,
            json={"conversationId": cid, "title": title},
        )
        if resp.status_code != 201:
            raise AssertionError(
                f"POST /v1/conversations ({cid}) expected 201, got "
                f"{resp.status_code}: {resp.text[:400]}"
            )
        body = resp.json()
        if not isinstance(body, dict):
            raise AssertionError(
                f"POST /v1/conversations ({cid}) returned non-object: {body!r}"
            )
        return body

    def create_conversations(self, token: str, cids=("conv-1", "conv-2")) -> None:
        titles = {
            "conv-1": "Main",
            "conv-2": CONV_TITLE_CANARY,
            "conv-3": "Third",
        }
        existing = set()
        resp = self.list_conversations(token)
        if resp.status_code == 200:
            try:
                for item in resp.json().get("conversations", []):
                    if isinstance(item, dict) and item.get("conversationId"):
                        existing.add(item["conversationId"])
            except Exception:  # noqa: BLE001 - best effort pre-seed check
                existing = set()
        for cid in cids:
            if cid in existing:
                continue
            self.create_conversation(token, cid, titles.get(cid, cid))

    def send_trigger(self, token: str, cid: str, text: str):
        key = "cm-" + secrets.token_hex(8)
        body = {
            "clientMsgId": key,
            "text": text,
            "queuedAt": datetime.now(timezone.utc).isoformat(),
        }
        resp = self.gateway_request(
            "POST",
            f"/v1/conversations/{cid}/messages",
            token=token,
            json=body,
            headers={"Idempotency-Key": key},
        )
        if resp.status_code != 202:
            raise AssertionError(
                f"POST /v1/conversations/{cid}/messages ({text!r}) expected "
                f"202, got {resp.status_code}: {resp.text[:400]}"
            )
        return resp

    def list_conversations(self, token: str):
        return self.gateway_request("GET", "/v1/conversations", token=token)

    def snapshot(self, token: str, cid: str):
        return self.gateway_request(
            "GET", f"/v1/conversations/{cid}", token=token
        )

    def resolve_prompt(
        self,
        token: str,
        cid: str,
        pid: str,
        revision: int,
        decision: str = "deny",
        client=None,
    ):
        key = f"resp-{pid}-{secrets.token_hex(4)}"
        body = {
            "clientMsgId": key,
            "promptRevision": revision,
            "answer": {"kind": "decision", "decision": decision},
        }
        path = f"/v1/conversations/{cid}/prompts/{pid}/responses"
        headers = {"Idempotency-Key": key}
        if client is not None:
            resp = client.post(path, json=body, headers=headers)
        else:
            resp = self.gateway_request(
                "POST", path, token=token, json=body, headers=headers
            )
        if resp.status_code != 200:
            raise AssertionError(
                f"POST {path} expected 200, got {resp.status_code}: "
                f"{resp.text[:400]}"
            )
        return resp

    def respond_secret(
        self, token: str, cid: str, pid: str, value: str, client=None
    ):
        key = f"sec-{secrets.token_hex(4)}"
        body = {"clientMsgId": key, "value": value}
        path = f"/v1/conversations/{cid}/secret-prompts/{pid}/response"
        if client is not None:
            resp = client.post(path, json=body)
        else:
            resp = self.gateway_request("POST", path, token=token, json=body)
        if resp.status_code != 200:
            raise AssertionError(
                f"POST {path} expected 200, got {resp.status_code}: "
                f"{resp.text[:400]}"
            )
        return resp

    def dismiss_secret(self, token: str, cid: str, pid: str, client=None):
        path = f"/v1/conversations/{cid}/secret-prompts/{pid}"
        if client is not None:
            resp = client.delete(path)
        else:
            resp = self.gateway_request("DELETE", path, token=token)
        if resp.status_code not in (200, 204):
            raise AssertionError(
                f"DELETE {path} expected 200/204, got {resp.status_code}: "
                f"{resp.text[:400]}"
            )
        return resp

    # -- bounded waits ------------------------------------------------------

    def wait_list(
        self,
        token: str,
        predicate: Callable[[dict], bool],
        timeout: float = 10.0,
        interval: float = 0.2,
        description: str = "conversation list condition",
    ) -> dict:
        deadline = time.monotonic() + timeout
        last = None
        last_status = None
        while time.monotonic() < deadline:
            resp = self.list_conversations(token)
            last_status = resp.status_code
            if resp.status_code == 200:
                try:
                    last = resp.json()
                except Exception:  # noqa: BLE001 - diagnostics
                    last = None
                if isinstance(last, dict):
                    try:
                        if predicate(last):
                            return last
                    except Exception:  # noqa: BLE001 - predicate on bad shape
                        pass
            time.sleep(interval)
        raise HarnessError(
            f"timed out after {timeout:.1f}s waiting for {description}; "
            f"last status={last_status}, last body={last!r}"
        )

    def wait_snapshot(
        self,
        token: str,
        cid: str,
        predicate: Callable[[dict], bool],
        timeout: float = 10.0,
        interval: float = 0.2,
        description: str = "snapshot condition",
    ) -> dict:
        deadline = time.monotonic() + timeout
        last = None
        last_status = None
        while time.monotonic() < deadline:
            resp = self.snapshot(token, cid)
            last_status = resp.status_code
            if resp.status_code == 200:
                try:
                    last = resp.json()
                except Exception:  # noqa: BLE001 - diagnostics
                    last = None
                if isinstance(last, dict):
                    try:
                        if predicate(last):
                            return last
                    except Exception:  # noqa: BLE001 - predicate on bad shape
                        pass
            time.sleep(interval)
        raise HarnessError(
            f"timed out after {timeout:.1f}s waiting for {description} on "
            f"{cid!r}; last status={last_status}, last snapshot={last!r}"
        )

    def wait_effect(
        self,
        predicate: Callable[[list], bool],
        timeout: float = 10.0,
        interval: float = 0.2,
        description: str = "effects condition",
    ) -> list:
        deadline = time.monotonic() + timeout
        last: list = []
        while time.monotonic() < deadline:
            last = self.effects()
            try:
                if predicate(last):
                    return last
            except Exception:  # noqa: BLE001 - predicate on bad shape
                pass
            time.sleep(interval)
        raise HarnessError(
            f"timed out after {timeout:.1f}s waiting for {description}; "
            f"effects={last!r}"
        )

    wait_effects = wait_effect

    def open_events(
        self, token: str, cid: str, after: Optional[str] = None
    ) -> SseReader:
        return self.open_sse(cid, token, after=after)

    # -- state/journal byte scans ------------------------------------------

    def scan_state_for(self, needle: str) -> list:
        """Return state-dir file paths containing ``needle`` (journal bytes)."""
        raw = needle.encode("utf-8") if isinstance(needle, str) else bytes(needle)
        hits: list = []
        if not raw:
            return hits
        state_dir = Path(self.state_dir)
        if not state_dir.exists():
            return hits
        for path in sorted(state_dir.rglob("*")):
            if not path.is_file():
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if raw in data:
                hits.append(str(path))
        return hits
