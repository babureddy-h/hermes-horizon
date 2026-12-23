"""ADB / UI helpers for Batch B003 / F02 (uiautomator parsing + seams).

Separate from ``helpers.adb_utils`` (which stays immutable): adds
enabled/selected attributes, seam broadcasts, bounded node polls and the
:class:`AppSession` device flow used by S11-S18.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .adb_utils import HarnessError, run_cmd

SEAM_AUTH = "com.horizon.app.seam.AUTH"
SEAM_PAIR = "com.horizon.app.seam.PAIR"
SEAM_PLAYGROUND = "com.horizon.app.seam.PLAYGROUND"
APP_PACKAGE = "com.horizon.app"

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


@dataclass
class UiNode:
    desc: str
    text: str
    resource_id: str
    cls: str
    package: str
    clickable: bool
    enabled: bool
    selected: bool
    bounds: tuple

    @property
    def center(self) -> tuple:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    @property
    def searchable(self) -> str:
        return " ".join((self.desc, self.resource_id, self.text))


def _attr_true(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() == "true"


def parse_nodes(xml_text: str) -> list:
    """Parse uiautomator XML into :class:`UiNode` records.

    Missing ``enabled`` means True; ``enabled="false"`` means False.
    """
    start = xml_text.find("<")
    if start < 0:
        raise HarnessError("uiautomator dump did not contain any XML")
    root = ET.fromstring(xml_text[start:])
    nodes = []
    for el in root.iter("node"):
        a = el.attrib
        match = _BOUNDS_RE.search(a.get("bounds", ""))
        bounds = tuple(int(x) for x in match.groups()) if match else (0, 0, 0, 0)
        nodes.append(
            UiNode(
                desc=a.get("content-desc", ""),
                text=a.get("text", ""),
                resource_id=a.get("resource-id", ""),
                cls=a.get("class", ""),
                package=a.get("package", ""),
                clickable=_attr_true(a.get("clickable"), False),
                enabled=_attr_true(a.get("enabled"), True),
                selected=_attr_true(a.get("selected"), False),
                bounds=bounds,
            )
        )
    return nodes


def find_desc(nodes: list, needle: str) -> list:
    needle_l = needle.lower()
    return [n for n in nodes if needle_l in n.desc.lower()]


def has_desc(nodes: list, needle: str) -> bool:
    return bool(find_desc(nodes, needle))


def find_text(nodes: list, needle: str, exact: bool = False) -> list:
    if exact:
        return [n for n in nodes if n.text == needle]
    return [n for n in nodes if needle in n.text]


def texts_joined(nodes: list) -> str:
    return " ".join(n.text for n in nodes if n.text)


def dump_nodes(device) -> list:
    return parse_nodes(device.dump_xml())


def wait_nodes(
    device,
    predicate: Callable[[list], bool],
    timeout: float = 10.0,
    interval: float = 0.4,
    description: str = "condition",
) -> list:
    """Poll the UI hierarchy until ``predicate(nodes)`` is true (bounded)."""
    deadline = time.monotonic() + timeout
    last_xml = ""
    while time.monotonic() < deadline:
        try:
            last_xml = device.dump_xml()
            nodes = parse_nodes(last_xml)
        except HarnessError as exc:
            last_xml = f"<dump failed: {exc}>"
            time.sleep(interval)
            continue
        if predicate(nodes):
            return nodes
        time.sleep(interval)
    raise HarnessError(
        f"timed out after {timeout:.0f}s waiting for {description} on "
        f"{getattr(device, 'serial', '?')}; last dump snippet: "
        f"{last_xml[:800]}"
    )


def wait_desc(device, needle: str, timeout: float = 10.0) -> list:
    return wait_nodes(
        device,
        lambda ns: has_desc(ns, needle),
        timeout=timeout,
        description=f"content-desc containing {needle!r}",
    )


def wait_desc_gone(device, needle: str, timeout: float = 10.0) -> list:
    return wait_nodes(
        device,
        lambda ns: not has_desc(ns, needle),
        timeout=timeout,
        description=f"content-desc {needle!r} to disappear",
    )


def wait_text(device, text: str, timeout: float = 10.0) -> list:
    return wait_nodes(
        device,
        lambda ns: any(text in n.text for n in ns) or text in texts_joined(ns),
        timeout=timeout,
        description=f"text containing {text!r}",
    )


def node_desc(device, needle: str, timeout: float = 10.0) -> UiNode:
    nodes = wait_desc(device, needle, timeout=timeout)
    return find_desc(nodes, needle)[0]


def tap_desc(device, needle: str, timeout: float = 10.0) -> UiNode:
    node = node_desc(device, needle, timeout=timeout)
    cx, cy = node.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    return node


def type_into(device, needle: str, text: str, timeout: float = 10.0) -> UiNode:
    node = node_desc(device, needle, timeout=timeout)
    cx, cy = node.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    time.sleep(0.2)
    device.shell("input text " + shell_quote_android(text), timeout=15)
    return node


def clear_and_type(device, needle: str, text: str, timeout: float = 10.0) -> UiNode:
    node = node_desc(device, needle, timeout=timeout)
    cx, cy = node.center
    device.shell(f"input tap {cx} {cy}", timeout=15)
    time.sleep(0.2)
    device.shell("input keyevent 123", timeout=15)
    device.shell("input keyevent " + " ".join(["67"] * 40), timeout=30)
    device.shell("input text " + shell_quote_android(text), timeout=15)
    return node


# ---------------------------------------------------------------------------
# Android shell quoting + seam broadcasts
# ---------------------------------------------------------------------------


def _sh_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def shell_quote_android(text: str) -> str:
    """Quote text for ``adb shell input text`` (spaces -> %s, sh-safe)."""
    return _sh_single_quote(text.replace(" ", "%s"))


def broadcast_seam(
    device, action: str, extras: Optional[dict] = None, timeout: int = 30
) -> None:
    """Send a seam broadcast and require acknowledgment (rc 0 + completed)."""
    parts = ["am", "broadcast", "-a", action]
    for key, value in (extras or {}).items():
        parts.extend(["--es", str(key), _sh_single_quote(str(value))])
    cmd = " ".join(parts)
    proc = device.shell(cmd, timeout=timeout)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0 or "Broadcast completed" not in out:
        extra_names = sorted((extras or {}).keys())
        raise HarnessError(
            f"seam broadcast failed on {getattr(device, 'serial', '?')}: "
            f"action={action} extra_keys={extra_names}; rc={proc.returncode}; "
            f"output: {out!r}. The seam receiver must exist in the installed "
            "internal/debug build (BuildConfig.SEAM_ENABLED)."
        )


# ---------------------------------------------------------------------------
# App session: reset -> unlock -> pair -> chat, plus UI delegates
# ---------------------------------------------------------------------------


def remove_reverse(device, port: int) -> None:
    """Best-effort removal of an adb reverse mapping."""
    try:
        run_cmd(
            [device.adb, "-s", device.serial, "reverse", "--remove", f"tcp:{port}"],
            timeout=30,
        )
    except HarnessError:
        pass


class AppSession:
    """Drives the installed app through the internal/debug seams."""

    def __init__(self, device, repo_root: Path) -> None:
        self.device = device
        self.repo_root = Path(repo_root)

    # -- lifecycle ----------------------------------------------------------

    def reset(self) -> None:
        pkg_proc = self.device.shell(f"pm list packages {APP_PACKAGE}", timeout=30)
        pkg_out = (pkg_proc.stdout or "") + (pkg_proc.stderr or "")
        if f"package:{APP_PACKAGE}" not in pkg_out:
            raise HarnessError(
                f"{APP_PACKAGE} is not installed on "
                f"{getattr(self.device, 'serial', '?')}; install it first: "
                "(cd android && ./gradlew :app:assembleInternal) && "
                f"adb -s {self.device.serial} install -r "
                "android/app/build/outputs/apk/internal/app-internal.apk"
            )
        proc = self.device.shell(f"pm clear {APP_PACKAGE}", timeout=30)
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "Failed" in out:
            raise HarnessError(
                f"pm clear {APP_PACKAGE} failed on {self.device.serial}: {out!r}"
            )

    def reverse(self, port: int) -> None:
        proc = run_cmd(
            [
                self.device.adb,
                "-s",
                self.device.serial,
                "reverse",
                f"tcp:{port}",
                f"tcp:{port}",
            ],
            timeout=30,
        )
        if proc.returncode != 0:
            raise HarnessError(
                f"adb reverse tcp:{port} failed on {self.device.serial}: "
                f"{((proc.stdout or '') + (proc.stderr or '')).strip()}"
            )

    def boot_paired(self, gateway) -> None:
        self.reset()
        self.reverse(gateway.port)
        self.device.launch()
        wait_desc(self.device, "horizon_locked", timeout=10.0)
        broadcast_seam(self.device, SEAM_AUTH, {"result": "success"}, timeout=30)
        wait_desc(self.device, "horizon_unlocked", timeout=5.0)
        broadcast_seam(
            self.device,
            SEAM_PAIR,
            {"baseUrl": gateway.base_url, "token": gateway.bearer},
            timeout=30,
        )
        wait_desc(self.device, "horizon_chat_screen", timeout=10.0)

    def relaunch_unlocked(self) -> None:
        self.device.force_stop()
        time.sleep(0.3)
        self.device.launch()
        wait_desc(self.device, "horizon_locked", timeout=10.0)
        broadcast_seam(self.device, SEAM_AUTH, {"result": "success"}, timeout=30)
        wait_desc(self.device, "horizon_unlocked", timeout=5.0)
        wait_desc(self.device, "horizon_chat_screen", timeout=10.0)

    def send_composer(self, text: str) -> None:
        tap_desc(self.device, "horizon_composer_field", timeout=10.0)
        time.sleep(0.2)
        self.device.shell("input text " + shell_quote_android(text), timeout=15)
        time.sleep(0.1)
        tap_desc(self.device, "horizon_composer_send", timeout=10.0)

    # -- delegates ----------------------------------------------------------

    def dump_nodes(self) -> list:
        return dump_nodes(self.device)

    def tap_desc(self, needle: str, timeout: float = 10.0) -> UiNode:
        return tap_desc(self.device, needle, timeout=timeout)

    def type_into(self, needle: str, text: str, timeout: float = 10.0) -> UiNode:
        return type_into(self.device, needle, text, timeout=timeout)

    def clear_and_type(self, needle: str, text: str, timeout: float = 10.0) -> UiNode:
        return clear_and_type(self.device, needle, text, timeout=timeout)

    def wait_desc(self, needle: str, timeout: float = 10.0) -> list:
        return wait_desc(self.device, needle, timeout=timeout)

    def wait_desc_gone(self, needle: str, timeout: float = 10.0) -> list:
        return wait_desc_gone(self.device, needle, timeout=timeout)

    def wait_text(self, text: str, timeout: float = 10.0) -> list:
        return wait_text(self.device, text, timeout=timeout)

    def node_desc(self, needle: str, timeout: float = 10.0) -> UiNode:
        return node_desc(self.device, needle, timeout=timeout)

    def wait_nodes(self, predicate: Callable[[list], bool], timeout: float = 10.0,
                   description: str = "condition") -> list:
        return wait_nodes(
            self.device, predicate, timeout=timeout, description=description
        )


# ---------------------------------------------------------------------------
# App-private data / logcat scans (emulator google_apis AVDs allow adb root)
# ---------------------------------------------------------------------------

DEFAULT_SCAN_PATHS = (
    "/data/data/com.horizon.app",
    "/sdcard/Android/data/com.horizon.app",
)

_rooted_serials: set = set()


def _ensure_root(device) -> None:
    serial = getattr(device, "serial", "?")
    if serial in _rooted_serials:
        return
    run_cmd([device.adb, "-s", serial, "root"], timeout=30)
    run_cmd([device.adb, "-s", serial, "wait-for-device"], timeout=30)
    _rooted_serials.add(serial)


def root_scan(device, needle: str, paths=None) -> list:
    """Grep app-controlled paths on-device for ``needle``; return offending paths.

    Runs ``adb root`` once per serial, then a single grep per existing path
    (missing paths are ignored). ``needle`` must be token-safe.
    """
    _ensure_root(device)
    scan_paths = list(DEFAULT_SCAN_PATHS) if paths is None else list(paths)
    exists = []
    for path in scan_paths:
        proc = device.shell(
            f"[ -e {_sh_single_quote(path)} ] && echo yes || echo no", timeout=15
        )
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if out.splitlines() and out.splitlines()[-1].strip() == "yes":
            exists.append(path)
    if not exists:
        return []
    quoted_paths = " ".join(_sh_single_quote(p) for p in exists)
    proc = device.shell(
        f"grep -r -l -a {_sh_single_quote(needle)} {quoted_paths} "
        "2>/dev/null || true",
        timeout=15,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def logcat_dump(device) -> str:
    """Return the current logcat buffer (``-d -v brief``), bounded 30 s."""
    proc = run_cmd(
        [device.adb, "-s", device.serial, "logcat", "-d", "-v", "brief"],
        timeout=30,
    )
    if proc.returncode != 0:
        raise HarnessError(
            f"logcat -d failed on {getattr(device, 'serial', '?')}: "
            f"{((proc.stdout or '') + (proc.stderr or '')).strip()}"
        )
    return proc.stdout or ""


def app_alive(device, package: str = APP_PACKAGE) -> bool:
    """True when ``pidof <package>`` returns a live process id."""
    proc = device.shell(f"pidof {package}", timeout=15)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return bool(out)
