"""Fixtures for Batch B005 / Feature F05 (Pending Notifications, S24/S25).

Hard-fail everywhere: missing prerequisites become HarnessError -> pytest.fail,
never a skip/xfail.  Every spawned gateway stack, its clients/SSE readers, and
every adb reverse mapping are torn down after each test.  API-only tests do
not depend on a device fixture; the tablet fixture is used by pass-2 S25-T4.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import pytest

B005_DIR = Path(__file__).resolve().parent
TESTS_DIR = B005_DIR.parent
REPO_ROOT = TESTS_DIR.parent

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from helpers.adb_utils import (  # noqa: E402
    Device,
    HarnessError,
    get_prop,
    list_serials,
    resolve_adb,
    run_cmd,
)
from helpers.b003_ui import AppSession  # noqa: E402
from helpers.b005_pending import (  # noqa: E402
    B005_DEFAULT_ENV,
    PendingStack,
    b005_fixture,
)


class PendingFactory:
    """Callable factory spawning PendingStack instances and tracking them."""

    def __init__(self, repo_root: Path, tmp_path: Path) -> None:
        self.repo_root = repo_root
        self.tmp_path = tmp_path
        self.stacks: list = []
        self.devices_used: list = []

    def __call__(
        self,
        fixture: Optional[dict] = None,
        env: Optional[dict] = None,
    ) -> PendingStack:
        fixture_dict = b005_fixture() if fixture is None else fixture
        merged_env = dict(B005_DEFAULT_ENV)
        for key, value in (env or {}).items():
            if value is None:
                merged_env.pop(str(key), None)
            else:
                merged_env[str(key)] = str(value)
        stack = PendingStack(
            self.repo_root,
            self.tmp_path,
            fixture_dict=fixture_dict,
            env_overrides=merged_env,
        )
        try:
            stack.start()
        except HarnessError as exc:
            stack.stop()
            pytest.fail(str(exc))
        except Exception:
            stack.stop()
            raise
        self.stacks.append(stack)
        return stack


def _best_effort_remove_reverses(port: int, serials=None) -> None:
    try:
        adb = resolve_adb()
        if serials is None:
            serials = list_serials(adb)
    except HarnessError:
        return
    for serial in serials:
        try:
            run_cmd(
                [adb, "-s", serial, "reverse", "--remove", f"tcp:{port}"],
                timeout=30,
            )
        except HarnessError:
            pass


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def phone() -> Device:
    try:
        adb = resolve_adb()
        serials = list_serials(adb)
    except HarnessError as exc:
        pytest.fail(str(exc))
    if not serials:
        pytest.fail(
            "No attached Android device. Start the primary AVD manually: "
            "emulator -avd horizon_phone_api35 (then confirm via `adb devices`)."
        )
    return Device(adb=adb, serial=serials[0], role="phone(horizon_phone_api35)")


@pytest.fixture(scope="session")
def tablet() -> Device:
    try:
        adb = resolve_adb()
        serials = list_serials(adb)
    except HarnessError as exc:
        pytest.fail(str(exc))
    hint = (
        "Start the tablet AVD manually: "
        "emulator -avd horizon_tablet_api35 (then confirm via `adb devices`)."
    )
    if not serials:
        pytest.fail(f"No attached Android device for the tablet fixture. {hint}")
    for serial in serials:
        name_text = ""
        try:
            proc = run_cmd(
                [adb, "-s", serial, "emu", "avd", "name"], timeout=15
            )
            name_text += (proc.stdout or "") + (proc.stderr or "")
        except HarnessError:
            pass
        for prop in ("ro.boot.qemu.avd_name", "ro.kernel.qemu.avd_name"):
            try:
                name_text += " " + get_prop(adb, serial, prop)
            except HarnessError:
                pass
        if "tablet" in name_text.lower():
            return Device(
                adb=adb, serial=serial, role="tablet(horizon_tablet_api35)"
            )
    pytest.fail(
        "No attached AVD whose name contains 'tablet' (checked `adb -s <serial> "
        f"emu avd name` on {serials!r}). {hint}"
    )


@pytest.fixture
def pending_factory(repo_root: Path, tmp_path: Path):
    factory = PendingFactory(repo_root, tmp_path)
    yield factory
    for stack in list(factory.stacks):
        _best_effort_remove_reverses(stack.port)
        try:
            stack.stop()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
    factory.stacks.clear()


@pytest.fixture
def pending_stack(pending_factory: PendingFactory) -> PendingStack:
    """A default B005 PendingStack (interval 10 s, secret TTL 120 s)."""
    return pending_factory()


@pytest.fixture
def app_session(phone: Device, repo_root: Path) -> AppSession:
    """Bare AppSession bound to the phone (tests drive B005 flows)."""
    return AppSession(phone, repo_root)
