"""ADB / device-side helpers for the Sprint 1 immutable contract suite.

Conventions enforced across the whole harness:

* Every adb invocation goes through ``subprocess`` with an explicit
  ``-s <serial>``; binary captures (screencap, exec-out) never use text mode.
* The adb binary is resolved from ``$ANDROID_HOME/platform-tools/adb`` first,
  falling back to ``adb`` on ``PATH``.
* No test ever boots an emulator; a missing device is a hard failure naming
  the AVD that the orchestrator must start manually.
* Waits are bounded polls (default max 10 s) or the fixed sleeps dictated by
  the frozen contract encodings.
* Missing prerequisites raise :class:`HarnessError` with the command that
  would provide them; test code converts those into ``pytest.fail`` (never
  ``pytest.skip`` -- a skipped case counts as NOT passed).
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

# ---------------------------------------------------------------------------
# Frozen identifiers: content-desc contract + AUTH seam the app must honour.
# ---------------------------------------------------------------------------

APP_PACKAGE = "com.horizon.app"
MAIN_ACTIVITY = ".MainActivity"  # launched as com.horizon.app/.MainActivity
LOCKED_DESC = "horizon_locked"  # lock-screen marker content-desc
UNLOCKED_DESC = "horizon_unlocked"  # post-auth marker content-desc
RETRY_DESC = "horizon_auth_retry"  # retry affordance on the lock screen
SEAM_AUTH_ACTION = "com.horizon.app.seam.AUTH"  # internal-build test seam
SEAM_RESULT_EXTRA = "result"  # string extra: success | cancel | deny
SEAM_RESULTS = ("success", "cancel", "deny")
SYSTEM_UI_PACKAGE = "com.android.systemui"
DUMP_PATH = "/sdcard/window_dump.xml"

#: Zero-content scan: no node may match these words in desc/resource-id/text.
CONTENT_FORBIDDEN_RE = re.compile(
    r"chat|thread|message|conversation|panel|preview|history", re.IGNORECASE
)
#: System credential/biometric prompt text markers.
SYSTEM_PROMPT_TEXT_RE = re.compile(
    r"unlock|fingerprint|PIN|pattern|password", re.IGNORECASE
)
#: Bypass affordances that must never exist while locked.
BYPASS_FORBIDDEN_RE = re.compile(
    r"skip|bypass|enter.?without|continue.?anyway", re.IGNORECASE
)

# Keycodes used by the frozen encodings.
KEYCODE_BACK = 4
KEYCODE_ENTER = 66
KEYCODE_HOME = 3
KEYCODE_RECENTS = 187
KEYCODE_WAKEUP = 224


class HarnessError(RuntimeError):
    """Raised for any missing prerequisite (no adb, no device, no APK, ...)."""


def run_cmd(
    argv: Sequence[str],
    *,
    timeout: int = 30,
    cwd: Optional[str] = None,
    env: Optional[dict] = None,
    binary: bool = False,
) -> subprocess.CompletedProcess:
    """Run a subprocess capturing output; convert timeouts/OSErrors to HarnessError.

    ``binary=True`` skips text decoding (needed for ``exec-out`` payloads such
    as screencap PNGs).
    """
    kwargs: dict = {"capture_output": True, "timeout": timeout, "cwd": cwd, "env": env}
    if not binary:
        kwargs["text"] = True
    try:
        return subprocess.run(list(argv), **kwargs)  # type: ignore[arg-type]
    except subprocess.TimeoutExpired as exc:
        raise HarnessError(f"command timed out after {timeout}s: {list(argv)!r}") from exc
    except OSError as exc:
        raise HarnessError(f"could not execute {list(argv)!r}: {exc}") from exc


def resolve_adb() -> str:
    """Resolve the adb binary: $ANDROID_HOME/platform-tools/adb, else PATH."""
    home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if home:
        candidate = Path(home) / "platform-tools" / "adb"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which("adb")
    if found:
        return found
    raise HarnessError(
        "adb not found. Install Android platform-tools or export ANDROID_HOME "
        "(expected $ANDROID_HOME/platform-tools/adb); running "
        "scripts/setup_dev_test_env.sh provides both."
    )


def list_serials(adb: str) -> list:
    """Return serials of devices in the ``device`` (ready) state."""
    proc = run_cmd([adb, "devices"], timeout=30)
    if proc.returncode != 0:
        raise HarnessError(f"`adb devices` failed: {(proc.stderr or '').strip()}")
    serials = []
    for line in (proc.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


def get_prop(adb: str, serial: str, prop: str) -> str:
    """Read a system property on ``serial``; empty string on failure."""
    proc = run_cmd([adb, "-s", serial, "shell", "getprop", prop], timeout=30)
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def settle(seconds: float) -> None:
    """Fixed wait used by the contract's dictated sequences."""
    time.sleep(seconds)


def wait_until(
    predicate: Callable[[], bool],
    *,
    timeout: float = 10.0,
    interval: float = 0.5,
    description: str = "condition",
) -> None:
    """Poll ``predicate`` until true; raise HarnessError on expiry."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise HarnessError(f"timed out after {timeout:.0f}s waiting for {description}")


# ---------------------------------------------------------------------------
# uiautomator dump parsing
# ---------------------------------------------------------------------------

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


@dataclass
class DumpNode:
    """One ``<node>`` from a uiautomator hierarchy dump."""

    package: str
    cls: str
    text: str
    content_desc: str
    resource_id: str
    clickable: bool
    bounds: tuple  # (x1, y1, x2, y2); (0, 0, 0, 0) when unparsable

    @property
    def searchable(self) -> str:
        """All human/machine-readable surface of the node, joined."""
        return " ".join((self.content_desc, self.resource_id, self.text))

    @property
    def center(self) -> tuple:
        x1, y1, x2, y2 = self.bounds
        return ((x1 + x2) // 2, (y1 + y2) // 2)


def parse_dump_xml(xml_text: str) -> list:
    """Parse a uiautomator dump into :class:`DumpNode` records."""
    start = xml_text.find("<")
    if start < 0:
        raise HarnessError("uiautomator dump did not contain any XML")
    root = ET.fromstring(xml_text[start:])
    nodes = []
    for el in root.iter("node"):
        a = el.attrib
        m = _BOUNDS_RE.search(a.get("bounds", ""))
        bounds = tuple(int(x) for x in m.groups()) if m else (0, 0, 0, 0)
        nodes.append(
            DumpNode(
                package=a.get("package", ""),
                cls=a.get("class", ""),
                text=a.get("text", ""),
                content_desc=a.get("content-desc", ""),
                resource_id=a.get("resource-id", ""),
                clickable=a.get("clickable", "") == "true",
                bounds=bounds,
            )
        )
    return nodes


# ---------------------------------------------------------------------------
# Predicate helpers (pure functions over DumpNode lists)
# ---------------------------------------------------------------------------


def app_lock_screen_visible(nodes: list) -> bool:
    """True when the app's own lock screen marker is on screen."""
    return any(LOCKED_DESC.lower() in n.content_desc.lower() for n in nodes)


def unlocked_visible(nodes: list) -> bool:
    """True when the app's unlocked marker is on screen."""
    return any(UNLOCKED_DESC.lower() in n.content_desc.lower() for n in nodes)


def is_system_credential_prompt(nodes: list) -> bool:
    """True when a SystemUI credential/biometric prompt window is showing.

    Matches the frozen encoding: a ``com.android.systemui`` node that is an
    EditText / password field, or whose text/desc/resource-id matches
    /unlock|fingerprint|PIN|pattern|password/i.
    """
    for n in nodes:
        if n.package != SYSTEM_UI_PACKAGE:
            continue
        if "edittext" in n.cls.lower() or "password" in n.searchable.lower():
            return True
        if SYSTEM_PROMPT_TEXT_RE.search(n.searchable):
            return True
    return False


def auth_prompt_present(nodes: list) -> bool:
    """True when ANY auth UI is present: app lock screen or system prompt."""
    return app_lock_screen_visible(nodes) or is_system_credential_prompt(nodes)


def content_nodes(nodes: list) -> list:
    """Nodes leaking chat/thread/message/conversation/panel/preview/history."""
    return [n for n in nodes if CONTENT_FORBIDDEN_RE.search(n.searchable)]


def bypass_nodes(nodes: list) -> list:
    """Clickable nodes offering a skip/bypass path (must be empty while locked)."""
    return [
        n
        for n in nodes
        if n.clickable and BYPASS_FORBIDDEN_RE.search(f"{n.content_desc} {n.resource_id}")
    ]


def mean_luminance(png_bytes: bytes) -> float:
    """Decode a PNG and return its mean luminance (0-255) in grayscale.

    Pillow is imported lazily so the rest of the harness works without it;
    a missing Pillow is a hard failure naming ``tests/requirements-dev.txt``.
    """
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise HarnessError(
            "Pillow is required for pixel analysis: "
            ".venv/bin/pip install -r tests/requirements-dev.txt"
        ) from exc
    img = Image.open(io.BytesIO(png_bytes))
    gray = img.convert("L")
    data = gray.tobytes()
    if not data:
        raise HarnessError("decoded screenshot has zero pixels")
    return sum(data) / len(data)


# ---------------------------------------------------------------------------
# Device wrapper: every operation addresses the device with -s <serial>.
# ---------------------------------------------------------------------------


class Device:
    """Thin wrapper around one connected Android device."""

    def __init__(self, adb: str, serial: str, role: str) -> None:
        self.adb = adb
        self.serial = serial
        self.role = role

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Device(serial={self.serial!r}, role={self.role!r})"

    # -- primitives ---------------------------------------------------------

    def shell(self, command: str, *, timeout: int = 30) -> subprocess.CompletedProcess:
        """Run an on-device shell command; returns the CompletedProcess."""
        return run_cmd([self.adb, "-s", self.serial, "shell", command], timeout=timeout)

    def keyevent(self, code: int) -> None:
        self.shell(f"input keyevent {code}", timeout=15)

    def input_text(self, text: str) -> None:
        self.shell(f"input text {text}", timeout=15)

    def wake(self) -> None:
        """Ensure the screen is on (KEYCODE_WAKEUP)."""
        self.keyevent(KEYCODE_WAKEUP)

    # -- app lifecycle ------------------------------------------------------

    def force_stop(self) -> None:
        self.shell(f"am force-stop {APP_PACKAGE}", timeout=30)

    def launch(self) -> subprocess.CompletedProcess:
        """Cold-start the main activity via ``am start -W``.

        Raises HarnessError (naming the assemble/install commands that would
        fix it) when the activity cannot be started.
        """
        proc = self.shell(f"am start -W -n {APP_PACKAGE}/{MAIN_ACTIVITY}", timeout=30)
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "Error type" in out or "does not exist" in out:
            raise HarnessError(
                f"failed to launch {APP_PACKAGE}/{MAIN_ACTIVITY} on {self.serial}: {out}\n"
                f"If the app is not installed yet: (cd android && ./gradlew "
                f":app:assembleInternal) && adb -s {self.serial} install -r "
                f"android/app/build/outputs/apk/internal/app-internal.apk"
            )
        return proc

    def install_apk(self, apk: Path) -> subprocess.CompletedProcess:
        """``adb install -r -t`` an APK (helper for environment preparation)."""
        proc = run_cmd(
            [self.adb, "-s", self.serial, "install", "-r", "-t", str(apk)], timeout=300
        )
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "Success" not in out:
            raise HarnessError(f"install of {apk} failed on {self.serial}: {out}")
        return proc

    # -- AUTH test seam (internal/debug builds only) --------------------------

    def broadcast_seam_auth(self, result: str) -> subprocess.CompletedProcess:
        """Fire the manifest-declared AUTH seam receiver.

        Action ``com.horizon.app.seam.AUTH``, string extra ``result`` in
        {success, cancel, deny}. The seam substitutes for the BiometricPrompt
        callbacks and is inert in release builds.
        """
        if result not in SEAM_RESULTS:
            raise HarnessError(f"seam result must be one of {SEAM_RESULTS}, got {result!r}")
        proc = self.shell(
            f"am broadcast -a {SEAM_AUTH_ACTION} --es {SEAM_RESULT_EXTRA} {result}",
            timeout=30,
        )
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if proc.returncode != 0 or "Broadcast completed" not in out:
            raise HarnessError(
                f"AUTH seam broadcast failed on {self.serial}: {out}\n"
                "The seam receiver (action com.horizon.app.seam.AUTH) must exist in the "
                "installed internal/debug build."
            )
        return proc

    # -- inspection ------------------------------------------------------------

    def dump_xml(self, *, retries: int = 2) -> str:
        """Capture a fresh uiautomator dump, retrying twice on dump races.

        Flow: remove stale dump -> ``uiautomator dump`` -> ``exec-out cat`` ->
        validate the XML parses. Returns the raw XML text.
        """
        last_err = "unknown"
        for _attempt in range(retries + 1):
            self.shell(f"rm -f {DUMP_PATH}", timeout=15)
            proc = self.shell(f"uiautomator dump {DUMP_PATH}", timeout=60)
            stdout = (proc.stdout or "").lower()
            if proc.returncode == 0 and "dumped" in stdout:
                cat = run_cmd(
                    [self.adb, "-s", self.serial, "exec-out", "cat", DUMP_PATH],
                    timeout=30,
                    binary=True,
                )
                if cat.returncode == 0 and cat.stdout:
                    text = cat.stdout.decode("utf-8", errors="replace")
                    try:
                        parse_dump_xml(text)
                        return text
                    except Exception as exc:  # truncated/racy dump
                        last_err = f"dump parse failed: {exc}"
                else:
                    last_err = f"cat of dump failed rc={cat.returncode}"
            else:
                last_err = ((proc.stdout or "") + (proc.stderr or "")).strip() or "dump failed"
            time.sleep(1.0)
        raise HarnessError(
            f"uiautomator dump failed on {self.serial} after {retries + 1} attempts: {last_err}"
        )

    def nodes(self) -> list:
        """Current UI hierarchy as :class:`DumpNode` records."""
        return parse_dump_xml(self.dump_xml())

    def dump_snippet(self, limit: int = 1500) -> str:
        """Best-effort raw dump text for failure messages."""
        try:
            return self.dump_xml()[:limit]
        except HarnessError as exc:
            return f"<dump unavailable: {exc}>"

    def tap_content_desc(self, desc: str) -> DumpNode:
        """Tap the centre of the first node whose content-desc contains ``desc``."""
        nodes = [n for n in self.nodes() if desc.lower() in n.content_desc.lower()]
        if not nodes:
            raise HarnessError(
                f"no node with content-desc containing {desc!r} on {self.serial}"
            )
        node = nodes[0]
        cx, cy = node.center
        self.shell(f"input tap {cx} {cy}", timeout=15)
        return node

    def screencap_png(self) -> bytes:
        """``adb exec-out screencap -p`` as raw PNG bytes (binary-safe)."""
        proc = run_cmd(
            [self.adb, "-s", self.serial, "exec-out", "screencap", "-p"],
            timeout=60,
            binary=True,
        )
        if proc.returncode != 0 or not proc.stdout:
            raise HarnessError(
                f"screencap failed on {self.serial}: rc={proc.returncode}"
            )
        return proc.stdout