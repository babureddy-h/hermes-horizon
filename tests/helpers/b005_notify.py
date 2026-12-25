"""ADB notification, SharedPreferences, shade and permission helpers (B005).

Everything here talks to the internal/debug APK over adb only; nothing touches
the public network or reads real secrets.  Parsing of ``dumpsys notification
--noredact`` is deliberately tolerant across API 35 output layouts:
``NotificationRecord(...)`` blocks and ``android.title=``/``android.text=``
lines are both handled, and a missing app record parses to ``[]``.

Frozen B005 constants live here (channel id, notification id, prefs file) so
the S24/S25 tests assert the same identifiers the build must implement.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Callable, Optional

from .adb_utils import APP_PACKAGE, HarnessError, get_prop, run_cmd
from .b003_ui import dump_nodes, wait_nodes

__all__ = [
    "APP_CHANNEL_ID",
    "APP_CHANNEL_NAME",
    "APP_CHANNEL_IMPORTANCE",
    "APP_NOTIFICATION_ID",
    "AppChannel",
    "AppNotification",
    "NOTIFICATION_PREFS_FILE",
    "POST_NOTIFICATIONS",
    "allow_permission_dialog",
    "app_channels",
    "app_notifications",
    "assert_no_permission_dialog",
    "clear_logcat",
    "collapse_shade",
    "deny_permission_dialog",
    "dumpsys_notification",
    "ensure_root",
    "expand_notification_shade",
    "expected_pending_text",
    "grant_notifications",
    "parse_channels",
    "parse_notifications",
    "read_prefs",
    "revoke_notifications",
    "tap_shade_text",
    "wait_app_notification",
    "wait_no_app_notification",
    "wait_permission_dialog",
    "wait_prefs",
    "wait_shade_text",
]

APP_CHANNEL_ID = "horizon_pending"
APP_CHANNEL_NAME = "Pending items"
APP_CHANNEL_IMPORTANCE = 3  # NotificationManager.IMPORTANCE_DEFAULT
APP_NOTIFICATION_ID = 1001
NOTIFICATION_PREFS_FILE = "pending_notifications"
POST_NOTIFICATIONS = "android.permission.POST_NOTIFICATIONS"

_PERMISSION_CONTROLLER_PACKAGES = (
    "com.android.permissioncontroller",
    "com.google.android.permissioncontroller",
)


def expected_pending_text(count: int) -> str:
    """Frozen count-only notification copy."""
    if count == 1:
        return "You have 1 pending item"
    return f"You have {count} pending items"


# ---------------------------------------------------------------------------
# dumpsys notification parsing
# ---------------------------------------------------------------------------


@dataclass
class AppNotification:
    id: Optional[int]
    tag: Optional[str]
    channel_id: Optional[str]
    title: Optional[str]
    text: Optional[str]
    visibility: Optional[str]
    private: bool
    has_content_intent: bool
    raw: str
    package: str = APP_PACKAGE


@dataclass
class AppChannel:
    id: Optional[str]
    name: Optional[str]
    importance: Optional[int]
    raw: str
    package: Optional[str] = None


def dumpsys_notification(device) -> str:
    """Return ``adb shell dumpsys notification --noredact`` output."""
    proc = device.shell("dumpsys notification --noredact", timeout=30)
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        raise HarnessError(
            "dumpsys notification --noredact failed on "
            f"{getattr(device, 'serial', '?')} (rc={proc.returncode}): "
            f"{out[:800]}"
        )
    return proc.stdout or ""


_RECORD_START_RE = re.compile(r"NotificationRecord\(")
_SECTION_BREAK_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"mArchive\b|"
    r"NotificationChannel\{|"
    r"(?:Notification\s+)?[Cc]hannels?\s+for\s+[A-Za-z0-9_.]+|"
    r"App\s+Settings\s*:|"
    r"Usage\s+Stats\s*:|"
    r"Notification\s+Channel\s+List"
    r")"
)


def _active_notification_text(text: str) -> str:
    """Slice out only the active notification list (stop at archive/channels)."""
    first = text.find("NotificationRecord(")
    if first < 0:
        return ""
    body = text[first:]
    match = _SECTION_BREAK_RE.search(body, len("NotificationRecord("))
    if match:
        body = body[: match.start()]
    return body


def _extract_extra(segment: str, key: str) -> Optional[str]:
    escaped = re.escape(key)
    match = re.search(
        rf"(?m)^[ \t]*{escaped}\s*=\s*String\s*\((.*)\)\s*$", segment
    )
    if match:
        return match.group(1)
    match = re.search(rf"(?m)^[ \t]*{escaped}\s*=\s*(.+?)\s*$", segment)
    if match:
        value = match.group(1).strip()
        if value.lower() in ("null", "none"):
            return None
        if value.startswith("String (") and value.endswith(")"):
            value = value[len("String (") : -1]
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        return value
    match = re.search(rf"{escaped}\s*=\s*String\s*\(([^)]*)\)", segment)
    if match:
        return match.group(1)
    return None


def _parse_visibility(segment: str) -> tuple:
    visibility = None
    match = re.search(r"VISIBILITY_(PRIVATE|PUBLIC|SECRET)", segment)
    if match:
        visibility = "VISIBILITY_" + match.group(1)
    else:
        match = re.search(
            r"(?i)\b(?:m)?vis(?:ibility)?\s*[=:]\s*['\"]?"
            r"([A-Za-z0-9_-]+)",
            segment,
        )
        if match:
            value = match.group(1).upper()
            if value in ("PRIVATE", "PUBLIC", "SECRET"):
                visibility = "VISIBILITY_" + value
            elif value == "0":
                visibility = "VISIBILITY_PRIVATE"
            elif value == "1":
                visibility = "VISIBILITY_PUBLIC"
    private = visibility == "VISIBILITY_PRIVATE" or "VISIBILITY_PRIVATE" in segment
    return visibility, private


def _parse_record(segment: str, package: str) -> Optional[AppNotification]:
    head = segment[:1500]
    pkg_match = re.search(r"pkg=([A-Za-z0-9_.]+)", head)
    if pkg_match:
        if pkg_match.group(1) != package:
            return None
    elif package not in head:
        return None

    id_match = re.search(r"\bid=(\d+)\b", head)
    notif_id = int(id_match.group(1)) if id_match else None

    tag_match = re.search(r"\btag=([^\s,)]+)", head)
    tag = tag_match.group(1) if tag_match else None
    if tag is not None and tag.lower() in ("null", "none", ""):
        tag = None

    channel_match = re.search(
        r"(?:\bchannel=|\bmChannelId=|\bchannelId=)([A-Za-z0-9_.-]+)",
        segment,
    )
    channel_id = channel_match.group(1) if channel_match else None

    title = _extract_extra(segment, "android.title")
    text = _extract_extra(segment, "android.text")
    visibility, private = _parse_visibility(segment)
    has_content_intent = bool(
        re.search(
            r"(?i)(?:m)?contentIntent\s*[=:]\s*(?!null\b)(?!None\b)\S+",
            segment,
        )
    )
    return AppNotification(
        id=notif_id,
        tag=tag,
        channel_id=channel_id,
        title=title,
        text=text,
        visibility=visibility,
        private=private,
        has_content_intent=has_content_intent,
        raw=segment.strip(),
        package=package,
    )


def parse_notifications(
    text: str, package: str = APP_PACKAGE
) -> list:
    """Parse app notifications from ``dumpsys notification --noredact``."""
    body = _active_notification_text(text)
    if not body:
        return []
    starts = [m.start() for m in _RECORD_START_RE.finditer(body)]
    records = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(body)
        segment = body[start:end]
        parsed = _parse_record(segment, package)
        if parsed is not None:
            records.append(parsed)
    return records


def parse_app_notifications(text: str, package: str = APP_PACKAGE) -> list:
    return parse_notifications(text, package=package)


def app_notifications(device, package: str = APP_PACKAGE) -> list:
    return parse_notifications(dumpsys_notification(device), package=package)


# ---------------------------------------------------------------------------
# Channel parsing
# ---------------------------------------------------------------------------

_CHANNEL_START_RE = re.compile(r"NotificationChannel\{")


def _extract_balanced(text: str, open_index: int) -> str:
    depth = 0
    quote: Optional[str] = None
    index = open_index
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        else:
            if char in ("'", '"'):
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[open_index : index + 1]
        index += 1
    return text[open_index : open_index + 4000]


def _context_package(text: str, position: int) -> Optional[str]:
    before = text[:position]
    patterns = [
        r"(?im)^[ \t]*(?:Notification\s+)?[Cc]hannels?\s+for\s+"
        r"([A-Za-z0-9_.]+)",
        r"(?im)^[ \t]*package\s*[=:]\s*([A-Za-z0-9_.]+)",
        r"(?im)^[ \t]*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)[ \t]*:[ \t]*$",
        r"mPkg\s*=\s*['\"]?([A-Za-z0-9_.]+)",
    ]
    best_pos = -1
    best_pkg = None
    for pattern in patterns:
        for match in re.finditer(pattern, before):
            if match.start() > best_pos:
                best_pos = match.start()
                best_pkg = match.group(1)
    return best_pkg


def parse_channels(text: str, package: str = APP_PACKAGE) -> list:
    """Parse notification channels attributed to ``package``."""
    channels = []
    for match in _CHANNEL_START_RE.finditer(text):
        brace = text.find("{", match.start())
        if brace < 0:
            continue
        raw = _extract_balanced(text, brace)
        id_match = re.search(r"mId\s*=\s*['\"]?([^,'\"\s}]+)", raw)
        channel_id = id_match.group(1) if id_match else None
        if channel_id is not None and channel_id.lower() in ("null", "none"):
            channel_id = None

        name_match = re.search(r"mName\s*=\s*(['\"]?)([^,'\"\n}]*)\1", raw)
        name = name_match.group(2).strip() if name_match else None
        if name is not None and name.lower() in ("null", "none", ""):
            name = None

        imp_match = re.search(r"mImportance\s*=\s*(\d+)", raw)
        if imp_match is None:
            imp_match = re.search(r"\bimportance\s*=\s*(\d+)", raw)
        importance = int(imp_match.group(1)) if imp_match else None

        pkg_match = re.search(r"mPkg\s*=\s*['\"]?([A-Za-z0-9_.]+)", raw)
        obj_pkg = pkg_match.group(1) if pkg_match else None
        context_pkg = _context_package(text, match.start())
        preceding = text[max(0, match.start() - 300) : match.start()]

        if obj_pkg is not None:
            belongs = obj_pkg == package
        elif package in raw or package in preceding:
            belongs = True
        elif context_pkg is not None:
            belongs = context_pkg == package
        else:
            # Last-resort fallback: the frozen channel id is app-specific.
            belongs = (
                package == APP_PACKAGE and channel_id == APP_CHANNEL_ID
            )
        if not belongs:
            continue
        channels.append(
            AppChannel(
                id=channel_id,
                name=name,
                importance=importance,
                raw=raw,
                package=package if obj_pkg is None else obj_pkg,
            )
        )
    return channels


def app_channels(device, package: str = APP_PACKAGE) -> list:
    return parse_channels(dumpsys_notification(device), package=package)


# ---------------------------------------------------------------------------
# Notification waits (bounded poll ~0.1 s)
# ---------------------------------------------------------------------------


def wait_app_notification(
    device,
    predicate: Callable[[list], bool],
    timeout: float = 10.0,
    description: str = "app notification condition",
    interval: float = 0.1,
) -> list:
    """Poll ``dumpsys notification`` until ``predicate(records)`` is true."""
    deadline = time.monotonic() + timeout
    last: list = []
    last_raw = ""
    while time.monotonic() < deadline:
        last_raw = dumpsys_notification(device)
        last = parse_notifications(last_raw)
        try:
            if predicate(last):
                return last
        except Exception:  # noqa: BLE001 - predicate on transient shape
            pass
        time.sleep(interval)
    raise HarnessError(
        f"timed out after {timeout:.1f}s waiting for {description} on "
        f"{getattr(device, 'serial', '?')}; app notifications: {last!r}; "
        f"dumpsys snippet: {last_raw[:1200]!r}"
    )


def wait_no_app_notification(
    device, timeout: float = 10.0, interval: float = 0.1
) -> list:
    return wait_app_notification(
        device,
        lambda records: len(records) == 0,
        timeout=timeout,
        description="no app notification",
        interval=interval,
    )


# ---------------------------------------------------------------------------
# SharedPreferences via adb root
# ---------------------------------------------------------------------------

_rooted_serials: set = set()


def ensure_root(device) -> None:
    """Root adbd once per serial (emulator google_apis images allow it)."""
    serial = getattr(device, "serial", "?")
    if serial in _rooted_serials:
        return
    proc = run_cmd([device.adb, "-s", serial, "root"], timeout=30)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    run_cmd([device.adb, "-s", serial, "wait-for-device"], timeout=30)
    uid = ""
    for _attempt in range(20):
        check = run_cmd(
            [device.adb, "-s", serial, "shell", "id", "-u"], timeout=15
        )
        uid = (check.stdout or "").strip()
        if uid == "0":
            break
        time.sleep(0.3)
    if uid != "0":
        raise HarnessError(
            f"adb root did not yield uid 0 on {serial} (got {uid!r}; "
            f"adb root output: {out!r}). B005 notification tests need an "
            "emulator google_apis image (adb root allowed) to read app "
            "SharedPreferences."
        )
    _rooted_serials.add(serial)


def _typed_pref(element: ET.Element):
    tag = element.tag.split("}")[-1]
    value = element.attrib.get("value")
    if tag in ("int", "long"):
        return int(value)
    if tag == "boolean":
        return str(value).strip().lower() == "true"
    if tag == "float":
        return float(value)
    if tag == "string":
        if value is not None:
            return value
        return element.text or ""
    if tag == "set":
        return [child.text or "" for child in list(element)]
    return value if value is not None else (element.text or "")


def read_prefs(
    device, name: str = NOTIFICATION_PREFS_FILE
) -> dict:
    """Read app SharedPreferences XML as typed values; missing -> ``{}``."""
    ensure_root(device)
    path = f"/data/data/{APP_PACKAGE}/shared_prefs/{name}.xml"
    marker = "__B005_MISSING_PREFS__"
    proc = device.shell(
        f"if [ -f '{path}' ]; then cat '{path}'; else echo {marker}; fi",
        timeout=15,
    )
    out = proc.stdout or ""
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        raise HarnessError(
            f"could not read SharedPreferences {path} on "
            f"{getattr(device, 'serial', '?')} (rc={proc.returncode}): {err}"
        )
    if not out.strip() or marker in out:
        return {}
    start = out.find("<")
    if start < 0:
        return {}
    try:
        root = ET.fromstring(out[start:].strip())
    except ET.ParseError as exc:
        raise HarnessError(
            f"could not parse SharedPreferences XML {name}.xml: {exc}; "
            f"snippet={out[:600]!r}"
        ) from exc
    values = {}
    for child in list(root):
        key = child.attrib.get("name")
        if not key:
            continue
        try:
            values[key] = _typed_pref(child)
        except (TypeError, ValueError):  # noqa: PERF203 - tolerant parse
            values[key] = child.attrib.get("value")
    return values


def wait_prefs(
    device,
    predicate: Callable[[dict], bool],
    timeout: float = 10.0,
    interval: float = 0.25,
    name: str = NOTIFICATION_PREFS_FILE,
    description: str = "prefs condition",
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = read_prefs(device, name)
        try:
            if predicate(last):
                return last
        except Exception:  # noqa: BLE001 - predicate on partial prefs
            pass
        time.sleep(interval)
    raise HarnessError(
        f"timed out after {timeout:.1f}s waiting for {description} in "
        f"{name}.xml on {getattr(device, 'serial', '?')}; last prefs: {last!r}"
    )


# ---------------------------------------------------------------------------
# Runtime notification permission
# ---------------------------------------------------------------------------


def _sdk_int(device) -> int:
    raw = get_prop(device.adb, device.serial, "ro.build.version.sdk")
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return 35


def _pm_permission(device, action: str) -> None:
    if _sdk_int(device) < 33:
        return
    proc = device.shell(
        f"pm {action} {APP_PACKAGE} {POST_NOTIFICATIONS}", timeout=30
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    bad = out.lower()
    if proc.returncode != 0 or "error" in bad or "exception" in bad:
        raise HarnessError(
            f"pm {action} {POST_NOTIFICATIONS} failed for {APP_PACKAGE} on "
            f"{getattr(device, 'serial', '?')}: rc={proc.returncode} out={out!r}"
        )


def grant_notifications(device) -> None:
    _pm_permission(device, "grant")


def revoke_notifications(device) -> None:
    _pm_permission(device, "revoke")


# ---------------------------------------------------------------------------
# Notification shade helpers
# ---------------------------------------------------------------------------


def expand_notification_shade(device) -> None:
    device.wake()
    proc = device.shell("cmd statusbar expand-notifications", timeout=15)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise HarnessError(
            f"cmd statusbar expand-notifications failed on "
            f"{getattr(device, 'serial', '?')}: rc={proc.returncode} out={out!r}"
        )


def collapse_shade(device) -> None:
    proc = device.shell("cmd statusbar collapse", timeout=15)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise HarnessError(
            f"cmd statusbar collapse failed on "
            f"{getattr(device, 'serial', '?')}: rc={proc.returncode} out={out!r}"
        )


def _node_label(nodes: list) -> str:
    return " ".join(
        f"{node.text} {node.desc}" for node in nodes
    ).lower()


def wait_shade_text(
    device, needle: str, timeout: float = 10.0
) -> list:
    needle_l = needle.lower()

    def predicate(nodes: list) -> bool:
        for node in nodes:
            label = f"{node.text} {node.desc}".lower()
            if needle_l in label:
                return True
        return False

    return wait_nodes(
        device,
        predicate,
        timeout=timeout,
        description=f"shade text {needle!r}",
    )


def tap_shade_text(device, needle: str, timeout: float = 10.0):
    nodes = wait_shade_text(device, needle, timeout=timeout)
    needle_l = needle.lower()
    for node in nodes:
        label = f"{node.text} {node.desc}".lower()
        if needle_l in label:
            cx, cy = node.center
            device.shell(f"input tap {cx} {cy}", timeout=15)
            return node
    raise HarnessError(
        f"shade text {needle!r} not found on "
        f"{getattr(device, 'serial', '?')} after wait"
    )


# ---------------------------------------------------------------------------
# System notification permission dialog (API 33+)
# ---------------------------------------------------------------------------


def _is_permission_dialog_nodes(nodes: list) -> bool:
    for node in nodes:
        resource_id = (node.resource_id or "").lower()
        if (
            "permission_allow_button" in resource_id
            or "permission_deny_button" in resource_id
        ):
            return True
        package = node.package or ""
        if package in _PERMISSION_CONTROLLER_PACKAGES:
            label = f"{node.text} {node.desc}".lower()
            if "notification" in label:
                return True
    return False


def wait_permission_dialog(device, timeout: float = 10.0) -> list:
    return wait_nodes(
        device,
        _is_permission_dialog_nodes,
        timeout=timeout,
        interval=0.3,
        description="system notification permission dialog",
    )


def _find_dialog_button(nodes: list, resource_key: str, labels: tuple):
    for node in nodes:
        resource_id = (node.resource_id or "").lower()
        if resource_key in resource_id:
            return node
    for node in nodes:
        label = f"{node.text} {node.desc}".lower()
        if any(label_key in label for label_key in labels):
            return node
    return None


def assert_no_permission_dialog(
    device, duration: float = 3.0, interval: float = 0.3
) -> None:
    """Fail if the system permission dialog appears during ``duration``."""
    deadline = time.monotonic() + duration
    last_nodes: list = []
    while True:
        last_nodes = dump_nodes(device)
        if _is_permission_dialog_nodes(last_nodes):
            raise AssertionError(
                "notification permission dialog appeared unexpectedly on "
                f"{getattr(device, 'serial', '?')}: "
                f"{[(n.resource_id, n.text, n.desc) for n in last_nodes][:20]!r}"
            )
        if time.monotonic() >= deadline:
            return
        time.sleep(interval)


def clear_logcat(device) -> None:
    """Clear the device logcat buffer (bounded)."""
    proc = device.shell("logcat -c", timeout=30)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise HarnessError(
            f"logcat -c failed on {getattr(device, 'serial', '?')}: "
            f"rc={proc.returncode} out={out!r}"
        )


def deny_permission_dialog(device, timeout: float = 10.0):
    nodes = wait_permission_dialog(device, timeout=timeout)
    button = _find_dialog_button(
        nodes,
        "permission_deny_button",
        ("don't allow", "dont allow", "deny", "not now", "don\u2019t allow"),
    )
    if button is None:
        raise HarnessError(
            "notification permission dialog deny button not found on "
            f"{getattr(device, 'serial', '?')}: "
            f"{[(n.resource_id, n.text, n.desc) for n in nodes][:20]!r}"
        )
    cx, cy = button.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    return button


def allow_permission_dialog(device, timeout: float = 10.0):
    nodes = wait_permission_dialog(device, timeout=timeout)
    button = _find_dialog_button(
        nodes,
        "permission_allow_button",
        ("allow",),
    )
    if button is None:
        raise HarnessError(
            "notification permission dialog allow button not found on "
            f"{getattr(device, 'serial', '?')}: "
            f"{[(n.resource_id, n.text, n.desc) for n in nodes][:20]!r}"
        )
    cx, cy = button.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    return button
