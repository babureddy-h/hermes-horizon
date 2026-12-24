"""Android UI helpers for Batch B004 / Feature F03 (identity, lockout, roles).

Reuses the immutable B003 primitives (:mod:`helpers.b003_ui`) and adds the
B004 identity tags, pairing flow and secondary-surface assertions.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from .adb_utils import HarnessError
from .b003_ui import (
    APP_PACKAGE,
    SEAM_AUTH,
    SEAM_PAIR,
    AppSession,
    broadcast_seam,
    dump_nodes,
    find_desc,
    has_desc,
    parse_nodes,
    remove_reverse,
    shell_quote_android,
    tap_desc,
    texts_joined,
    wait_desc,
    wait_nodes,
)

#: Owner/panel/playground controls a SECONDARY session must never expose.
OWNER_UI_FORBIDDEN = (
    "horizon_owner_",
    "horizon_panel",
    "horizon_admin",
    "horizon_playground",
    "horizon_people_access",
)

#: Account-switch affordances that must never exist on a single-identity UI.
ACCOUNT_SWITCH_FORBIDDEN = (
    "horizon_account_switch",
    "horizon_switch_account",
)

LOCKOUT_DESC = "horizon_access_revoked"
CHAT_SCREEN_DESC = "horizon_chat_screen"


def _has_desc_ci(nodes: list, needle: str) -> bool:
    needle_l = needle.lower()
    return any(needle_l in n.desc.lower() for n in nodes)


# ---------------------------------------------------------------------------
# Pairing / relaunch flow (internal/debug seam contract)
# ---------------------------------------------------------------------------


def boot_identity_app(device, repo_root: Path, gateway, token: str) -> AppSession:
    """Drive ``pm clear`` -> unlock -> adb reverse -> PAIR -> chat screen.

    ``gateway`` is an :class:`IdentityStack` (or anything exposing ``port`` and
    ``base_url``).  The app is expected to verify ``token`` against
    ``GET /v1/identity/me`` and store the identity before showing chat.
    """
    session = AppSession(device, repo_root)
    session.reset()
    device.launch()
    wait_desc(device, "horizon_locked", timeout=10.0)
    broadcast_seam(device, SEAM_AUTH, {"result": "success"}, timeout=30)
    wait_desc(device, "horizon_unlocked", timeout=5.0)
    session.reverse(gateway.port)
    broadcast_seam(
        device,
        SEAM_PAIR,
        {"baseUrl": gateway.base_url, "token": token},
        timeout=30,
    )
    wait_desc(device, CHAT_SCREEN_DESC, timeout=10.0)
    return session


def relaunch_and_auth(device) -> None:
    """Force-stop -> relaunch -> unlock via the AUTH seam (session persists)."""
    device.force_stop()
    time.sleep(0.3)
    device.launch()
    wait_desc(device, "horizon_locked", timeout=10.0)
    broadcast_seam(device, SEAM_AUTH, {"result": "success"}, timeout=30)
    wait_nodes(
        device,
        lambda ns: _has_desc_ci(ns, "horizon_unlocked")
        or _has_desc_ci(ns, LOCKOUT_DESC)
        or _has_desc_ci(ns, CHAT_SCREEN_DESC),
        timeout=5.0,
        description="post-auth unlocked/lockout screen",
    )


def broadcast_panel_seam_best_effort(device) -> None:
    """Fire the (optional) PANEL seam without requiring a receiver.

    The seam must not grant a secondary session any panel surface; a missing
    receiver is a valid outcome.
    """
    try:
        device.shell("am broadcast -a com.horizon.app.seam.PANEL", timeout=15)
    except HarnessError:
        pass


# ---------------------------------------------------------------------------
# Identity tags
# ---------------------------------------------------------------------------


def wait_identity_tag(device, person_id: str, timeout: float = 10.0) -> list:
    return wait_desc(
        device, f"horizon_identity_{person_id}", timeout=timeout
    )


def current_identity(device) -> dict:
    """Return ``{"personId": str|None, "role": "OWNER"|"SECONDARY"|None}``."""
    nodes = dump_nodes(device)
    person_id = None
    role = None
    for node in nodes:
        desc = node.desc or ""
        found = re.search(r"horizon_identity_([^\s]+)", desc)
        if found and person_id is None:
            person_id = found.group(1).strip()
        low = desc.lower()
        if "horizon_role_owner" in low:
            role = "OWNER"
        elif "horizon_role_secondary" in low:
            role = "SECONDARY"
    return {"personId": person_id, "role": role}


# ---------------------------------------------------------------------------
# Node predicates
# ---------------------------------------------------------------------------


def find_any_desc(nodes: list, substrings) -> list:
    needles = [str(s).lower() for s in substrings]
    return [
        n
        for n in nodes
        if any(needle in (n.desc or "").lower() for needle in needles)
    ]


def has_any_desc(nodes: list, substrings) -> bool:
    return bool(find_any_desc(nodes, substrings))


def assert_no_owner_ui(nodes: list) -> None:
    offending = find_any_desc(nodes, OWNER_UI_FORBIDDEN)
    assert not offending, (
        "SECONDARY surface exposes owner/panel/playground controls: "
        f"{[n.desc for n in offending]!r}"
    )


def assert_no_account_switch(nodes: list) -> None:
    offending = find_any_desc(nodes, ACCOUNT_SWITCH_FORBIDDEN)
    assert not offending, (
        "account-switch UI must not exist: "
        f"{[n.desc for n in offending]!r}"
    )


def lockout_text(nodes: list) -> str:
    """Visible text currently on screen (used for honest lockout reasons)."""
    return texts_joined(nodes)


def composer_present(nodes: list) -> bool:
    return has_desc(nodes, "horizon_composer_field") or has_desc(
        nodes, "horizon_composer_send"
    )


def assert_chat_gone(nodes: list) -> None:
    assert not has_desc(nodes, CHAT_SCREEN_DESC), (
        "chat screen marker must disappear while locked out"
    )
    assert not has_desc(nodes, "horizon_composer_field"), (
        "composer field must disappear while locked out"
    )
    assert not has_desc(nodes, "horizon_composer_send"), (
        "composer send button must disappear while locked out"
    )


def wait_lockout_screen(device, timeout: float = 10.0) -> list:
    """Wait for the honest lockout screen (``horizon_access_revoked``)."""
    return wait_nodes(
        device,
        lambda ns: has_desc(ns, LOCKOUT_DESC),
        timeout=timeout,
        description=f"lockout screen content-desc {LOCKOUT_DESC!r}",
    )


# ---------------------------------------------------------------------------
# Composer helpers (thin wrappers over b003_ui primitives)
# ---------------------------------------------------------------------------


def send_message(session, text: str) -> None:
    """Type ``text`` into the composer and tap Send."""
    session.send_composer(text)


def type_composer(session, text: str) -> None:
    node = tap_desc(session.device, "horizon_composer_field", timeout=10.0)
    time.sleep(0.2)
    session.device.shell("input text " + shell_quote_android(text), timeout=15)
    return node


def tap_composer_send(session) -> None:
    session.tap_desc("horizon_composer_send", timeout=10.0)
