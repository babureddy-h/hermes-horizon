"""Android UI helpers for Batch B005 / F05 (pending banner, lock gate, deep link).

Reuses the immutable B003/B004 primitives and adds the B005 notification-aware
app boot, top-of-ChatScreen pending banner helpers, lock-gate assertions and
``horizon://pending`` deep-link helpers.  Pass-1 only uses the boot/relaunch
parts; banner/deep-link/permission helpers are designed now for pass-2 S25.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from .adb_utils import APP_PACKAGE, HarnessError, is_system_credential_prompt
from .b003_ui import (
    SEAM_AUTH,
    SEAM_PAIR,
    AppSession,
    broadcast_seam,
    dump_nodes,
    has_desc,
    wait_desc,
    wait_nodes,
)
from .b005_notify import (
    ensure_root,
    expected_pending_text,
    grant_notifications,
    revoke_notifications,
)

__all__ = [
    "BANNER_DESC",
    "BANNER_DISMISS_DESC",
    "CHAT_SCREEN_DESC",
    "LOCKED_DESC",
    "PENDING_DEEP_LINK_HOST",
    "UNLOCKED_DESC",
    "app_lock_screen_present",
    "assert_banner_stays_hidden",
    "assert_locked_no_chat_or_surface",
    "banner_count_matches",
    "banner_desc_matches",
    "banner_nodes",
    "banner_dismiss_nodes",
    "banner_text_matches",
    "boot_pending_app",
    "broadcast_auth_result",
    "conversation_item_selected",
    "find_banner_node",
    "has_pending_banner",
    "launch_pending_deep_link",
    "locked_state_present",
    "pending_deep_link",
    "relaunch_to_chat",
    "relaunch_to_lock_gate",
    "selected_conversation",
    "surface_open_present",
    "tap_pending_banner",
    "tap_pending_banner_dismiss",
    "wait_chat_screen",
    "wait_conversation_selected",
    "wait_deep_link_target",
    "wait_lock_gate",
    "wait_locked_state",
    "wait_pending_banner",
    "wait_pending_banner_gone",
    "wait_pending_banner_strict",
    "wait_surface_open",
    "wait_surface_open_scrolling",
]

LOCKED_DESC = "horizon_locked"
UNLOCKED_DESC = "horizon_unlocked"
CHAT_SCREEN_DESC = "horizon_chat_screen"
BANNER_DESC = "horizon_pending_banner"
BANNER_DISMISS_DESC = "horizon_pending_banner_dismiss"
PENDING_DEEP_LINK_HOST = "horizon://pending"


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------------------
# App boot / relaunch
# ---------------------------------------------------------------------------


def boot_pending_app(
    device,
    repo_root: Path,
    stack,
    token: str,
    grant: bool = True,
    clear: bool = True,
    revoke: bool = False,
) -> AppSession:
    """pm clear -> optional revoke/grant -> unlock -> PAIR -> chat.

    ``adb root`` is established before ``adb reverse`` so later SharedPreferences
    reads never restart adbd and drop the reverse mapping mid-test.
    """
    session = AppSession(device, repo_root)
    ensure_root(device)
    if clear:
        session.reset()
    if revoke:
        revoke_notifications(device)
    if grant:
        grant_notifications(device)
    device.launch()
    wait_desc(device, LOCKED_DESC, timeout=10.0)
    broadcast_seam(device, SEAM_AUTH, {"result": "success"}, timeout=30)
    wait_desc(device, UNLOCKED_DESC, timeout=5.0)
    session.reverse(stack.port)
    broadcast_seam(
        device,
        SEAM_PAIR,
        {"baseUrl": stack.base_url, "token": token},
        timeout=30,
    )
    wait_desc(device, CHAT_SCREEN_DESC, timeout=10.0)
    return session


def relaunch_to_chat(device, timeout: float = 10.0) -> None:
    """force-stop -> launch -> AUTH seam success -> unlocked + chat screen."""
    device.force_stop()
    time.sleep(0.3)
    device.launch()
    wait_desc(device, LOCKED_DESC, timeout=timeout)
    broadcast_seam(device, SEAM_AUTH, {"result": "success"}, timeout=30)
    wait_desc(device, UNLOCKED_DESC, timeout=5.0)
    wait_desc(device, CHAT_SCREEN_DESC, timeout=timeout)


def relaunch_to_lock_gate(device, timeout: float = 10.0):
    """force-stop -> launch -> wait for the lock gate; returns nodes."""
    device.force_stop()
    time.sleep(0.3)
    device.launch()
    return wait_lock_gate(device, timeout=timeout)


# ---------------------------------------------------------------------------
# Lock gate / auth seam
# ---------------------------------------------------------------------------


def wait_lock_gate(device, timeout: float = 10.0) -> list:
    return wait_desc(device, LOCKED_DESC, timeout=timeout)


def app_lock_screen_present(nodes: list) -> bool:
    """True when the app's own ``horizon_locked`` marker is on screen.

    The marker must come from the app package (``com.horizon.app``).
    """
    return any(
        LOCKED_DESC in (n.desc or "").lower() and n.package == APP_PACKAGE
        for n in nodes
    )


def locked_state_present(nodes: list) -> bool:
    """App lock-screen marker OR the Android auth/credential prompt.

    On API 35 a real ``BiometricPrompt`` with ``DEVICE_CREDENTIAL`` can put the
    Android system credential prompt on top of the app window (stronger
    evidence that ``BiometricPrompt`` was invoked); the app's own
    ``horizon_locked`` node may then be absent from the dump even though the
    build is correct.  Accept either, matching the frozen S02 rule
    (``auth_prompt_present`` / ``is_system_credential_prompt``).
    """
    return app_lock_screen_present(nodes) or is_system_credential_prompt(nodes)


def wait_locked_state(device, timeout: float = 8.0) -> list:
    """Poll until locked state (app marker or Android auth prompt) is shown."""
    return wait_nodes(
        device,
        locked_state_present,
        timeout=timeout,
        description=(
            f"locked state ({LOCKED_DESC!r} from {APP_PACKAGE} or Android "
            "auth/credential prompt)"
        ),
    )


def wait_chat_screen(device, timeout: float = 10.0) -> list:
    return wait_desc(device, CHAT_SCREEN_DESC, timeout=timeout)


def broadcast_auth_result(device, result: str) -> None:
    broadcast_seam(device, SEAM_AUTH, {"result": result}, timeout=30)


def assert_locked_no_chat_or_surface(nodes: list) -> None:
    assert locked_state_present(nodes), (
        f"locked state missing: neither {LOCKED_DESC!r} from {APP_PACKAGE} "
        "nor the Android auth/credential prompt is visible while locked"
    )
    assert not has_desc(nodes, CHAT_SCREEN_DESC), (
        f"chat screen {CHAT_SCREEN_DESC!r} visible before auth"
    )
    leaked = [
        n.desc
        for n in nodes
        if "horizon_surface_" in (n.desc or "").lower()
    ]
    assert not leaked, f"surface tags visible before auth: {leaked!r}"
    assert not has_desc(nodes, "horizon_composer_field"), (
        "composer field visible before auth"
    )
    assert not has_desc(nodes, "horizon_composer_send"), (
        "composer send button visible before auth"
    )


# ---------------------------------------------------------------------------
# Pending banner (top of ChatScreen)
# ---------------------------------------------------------------------------


def _is_banner_dismiss(node) -> bool:
    return BANNER_DISMISS_DESC in (node.desc or "").lower()


def _is_banner_root(node) -> bool:
    desc = (node.desc or "").lower()
    return BANNER_DESC in desc and BANNER_DISMISS_DESC not in desc


def banner_nodes(nodes: list) -> list:
    return [n for n in nodes if _is_banner_root(n)]


def banner_dismiss_nodes(nodes: list) -> list:
    return [n for n in nodes if _is_banner_dismiss(n)]


def has_pending_banner(nodes: list) -> bool:
    return bool(banner_nodes(nodes))


def find_banner_node(nodes: list):
    found = banner_nodes(nodes)
    return found[0] if found else None


def _banner_label(node) -> str:
    return f"{node.desc or ''} {node.text or ''}".lower()


def banner_count_matches(nodes: list, count: int) -> bool:
    phrase = expected_pending_text(count).lower()
    for node in banner_nodes(nodes):
        label = _banner_label(node)
        if phrase in label:
            return True
        # Tolerate the generic phrase rendered as "You have N pending item(s)".
        if count == 1 and "you have 1 pending item" in label:
            return True
    return False


def wait_pending_banner(
    device, count: Optional[int] = None, timeout: float = 10.0
) -> list:
    def predicate(nodes: list) -> bool:
        if not has_pending_banner(nodes):
            return False
        if count is None:
            return True
        return banner_count_matches(nodes, count)

    suffix = "" if count is None else f" count={count}"
    return wait_nodes(
        device,
        predicate,
        timeout=timeout,
        description=f"pending banner{suffix}",
    )


def banner_desc_matches(nodes: list, count: int) -> bool:
    """True when a banner root's content-desc carries the generic count phrase."""
    phrase = expected_pending_text(count).lower()
    for node in banner_nodes(nodes):
        if phrase in (node.desc or "").lower():
            return True
    return False


def banner_text_matches(nodes: list, count: int) -> bool:
    """True when the generic count phrase is also visible as node text."""
    phrase = expected_pending_text(count).lower()
    return any(phrase in (node.text or "").lower() for node in nodes)


def wait_pending_banner_strict(
    device, count: int, timeout: float = 10.0
) -> list:
    """Banner root content-desc AND visible text carry the count phrase."""
    phrase = expected_pending_text(count)
    return wait_nodes(
        device,
        lambda nodes: (
            has_pending_banner(nodes)
            and banner_desc_matches(nodes, count)
            and banner_text_matches(nodes, count)
        ),
        timeout=timeout,
        description=(
            f"pending banner with desc + visible text {phrase!r}"
        ),
    )


def assert_banner_stays_hidden(
    device, duration: float = 1.0, interval: float = 0.25
) -> None:
    """Fail if the pending banner reappears during ``duration``."""
    deadline = time.monotonic() + duration
    while True:
        nodes = dump_nodes(device)
        if has_pending_banner(nodes):
            raise AssertionError(
                "pending banner reappeared unexpectedly on "
                f"{getattr(device, 'serial', '?')}: "
                f"{[n.desc for n in banner_nodes(nodes)][:5]!r}"
            )
        if time.monotonic() >= deadline:
            return
        time.sleep(interval)


def wait_pending_banner_gone(device, timeout: float = 10.0) -> list:
    return wait_nodes(
        device,
        lambda nodes: not has_pending_banner(nodes),
        timeout=timeout,
        description="pending banner gone",
    )


def tap_pending_banner(device, timeout: float = 10.0):
    nodes = wait_pending_banner(device, timeout=timeout)
    node = find_banner_node(nodes)
    cx, cy = node.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    return node


def tap_pending_banner_dismiss(device, timeout: float = 10.0):
    nodes = wait_nodes(
        device,
        lambda ns: bool(banner_dismiss_nodes(ns)),
        timeout=timeout,
        description="pending banner dismiss control",
    )
    node = banner_dismiss_nodes(nodes)[0]
    cx, cy = node.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    return node


# ---------------------------------------------------------------------------
# Deep link + surface target
# ---------------------------------------------------------------------------


def pending_deep_link(cid: str, pid: str) -> str:
    """Frozen ``horizon://pending?cid=<cid>&pid=<pid>`` (opaque ids only)."""
    return (
        f"{PENDING_DEEP_LINK_HOST}?cid={quote(str(cid), safe='')}"
        f"&pid={quote(str(pid), safe='')}"
    )


def launch_pending_deep_link(
    device, cid: str, pid: str, timeout: int = 30
):
    uri = pending_deep_link(cid, pid)
    proc = device.shell(
        f"am start -W -a android.intent.action.VIEW -d {_sh_quote(uri)} "
        f"{APP_PACKAGE}",
        timeout=timeout,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0 or "Error type" in out or "does not exist" in out:
        raise HarnessError(
            f"failed to launch pending deep link {uri!r} on "
            f"{getattr(device, 'serial', '?')}: {out}"
        )
    return proc


def wait_surface_open(device, sid: str, timeout: float = 10.0) -> list:
    return wait_desc(device, f"horizon_surface_{sid} open", timeout=timeout)


def surface_open_present(nodes: list, sid: str) -> bool:
    needle = f"horizon_surface_{sid} open".lower()
    return any(needle in (n.desc or "").lower() for n in nodes)


def _scroll_thread(device) -> None:
    """Best-effort swipe inside the chat thread toward newer entries."""
    try:
        nodes = dump_nodes(device)
    except HarnessError:
        return
    threads = [
        n
        for n in nodes
        if "horizon_chat_thread" in (n.desc or "").lower()
    ]
    if not threads:
        return
    x1, y1, x2, y2 = threads[0].bounds
    if y2 <= y1 or x2 <= x1:
        return
    cx = (x1 + x2) // 2
    top = y1 + int((y2 - y1) * 0.2)
    bottom = y1 + int((y2 - y1) * 0.8)
    device.shell(f"input swipe {cx} {bottom} {cx} {top} 300", timeout=15)


def wait_surface_open_scrolling(
    device, sid: str, timeout: float = 15.0
) -> list:
    """Wait for ``horizon_surface_<sid> open``, scrolling the thread if needed."""
    deadline = time.monotonic() + timeout
    last_nodes: list = []
    last_scroll = 0.0
    while True:
        try:
            last_nodes = dump_nodes(device)
        except HarnessError:
            last_nodes = []
        if surface_open_present(last_nodes, sid):
            return last_nodes
        if time.monotonic() >= deadline:
            raise HarnessError(
                f"timed out after {timeout:.1f}s waiting for "
                f"horizon_surface_{sid} open on "
                f"{getattr(device, 'serial', '?')}; descs="
                f"{[n.desc for n in last_nodes if n.desc][:40]!r}"
            )
        if time.monotonic() - last_scroll > 1.0:
            _scroll_thread(device)
            last_scroll = time.monotonic()
        time.sleep(0.25)


def conversation_item_selected(nodes: list, cid: str) -> bool:
    needle = f"horizon_conversation_item_{cid}".lower()
    for node in nodes:
        if needle in (node.desc or "").lower() and node.selected:
            return True
    return False


def selected_conversation(nodes: list) -> Optional[str]:
    marker = "horizon_conversation_item_"
    for node in nodes:
        desc = node.desc or ""
        if marker in desc and node.selected:
            return desc.split(marker, 1)[1].split()[0]
    return None


def wait_conversation_selected(
    device, cid: str, timeout: float = 10.0
) -> list:
    return wait_nodes(
        device,
        lambda ns: conversation_item_selected(ns, cid),
        timeout=timeout,
        description=f"conversation {cid!r} selected",
    )


def wait_deep_link_target(
    device, cid: str, sid: str, timeout: float = 15.0
) -> list:
    """Wait for the deep-linked conversation selected + surface visible."""
    nodes = wait_surface_open_scrolling(device, sid, timeout=timeout)
    if not conversation_item_selected(nodes, cid):
        nodes = wait_conversation_selected(device, cid, timeout=5.0)
    assert conversation_item_selected(nodes, cid), (
        f"deep link target conversation {cid!r} not selected: "
        f"selected={selected_conversation(nodes)!r}"
    )
    return nodes
