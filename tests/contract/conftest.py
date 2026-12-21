"""Session fixtures for the Sprint 1 immutable contract suite (prj-2612-04).

Fixtures defined here (all hard-fail with actionable messages; NEVER skip):

* ``repo_root``   -- repository root (parent of ``tests/``).
* ``adb_path``    -- resolved adb binary ($ANDROID_HOME/platform-tools/adb -> PATH).
* ``phone``       -- primary AVD ``horizon_phone_api35`` = first online device
                     (emulator-5554 typical). The suite never boots emulators.
* ``pin_device``  -- second AVD ``horizon_pin_only_35``: the online device
                     whose ``ro.product.device`` differs from the phone's, else
                     the first distinct serial. Only S02-T4 uses it; fails
                     clearly when only one device is attached.
* ``apk_paths``   -- lazy locator for internal/debug APK outputs; each accessor
                     hard-fails naming the Gradle command that produces it.
* ``gateway``     -- local HTTPS gateway stub on 127.0.0.1:8643 (reuse a
                     healthy external instance or spawn uvicorn; teardown stops
                     only what we spawned).
* ``fresh_app``   -- function-scoped force-stop + cold start + settle on the
                     phone device (returns the locked app ready for assertions).

``tests/`` is inserted at the front of ``sys.path`` so ``helpers`` imports
work from every test module.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

CONTRACT_DIR = Path(__file__).resolve().parent  # .../tests/contract
TESTS_DIR = CONTRACT_DIR.parent                 # .../tests
REPO_ROOT = TESTS_DIR.parent                    # repository root

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from helpers.adb_utils import (  # noqa: E402
    Device,
    HarnessError,
    get_prop,
    list_serials,
    resolve_adb,
)
from helpers.gateway_stub import GatewayHandle, start_gateway  # noqa: E402

#: Fixed settle time after a cold start before assertions run.
SETTLE_SECONDS = 1.5


class ApkLocator:
    """Lazy locator for Gradle APK outputs.

    Each accessor hard-fails (HarnessError) naming the exact assemble command
    that would produce the missing artifact; nothing is checked at fixture
    setup time so S01-T3 can run even while other variants are unbuilt.
    """

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.internal_dir = (
            repo_root / "android" / "app" / "build" / "outputs" / "apk" / "internal"
        )
        self.debug_dir = (
            repo_root / "android" / "app" / "build" / "outputs" / "apk" / "debug"
        )

    @property
    def internal(self) -> Path:
        apks = sorted(self.internal_dir.glob("*.apk"))
        if not apks:
            raise HarnessError(
                f"internal APK not found (looked in {self.internal_dir}). "
                "Build it first: (cd android && ./gradlew :app:assembleInternal)"
            )
        return apks[-1]

    @property
    def debug(self) -> Path:
        apks = sorted(self.debug_dir.glob("app-debug.apk")) or sorted(
            self.debug_dir.glob("*.apk")
        )
        if not apks:
            raise HarnessError(
                f"debug APK not found (looked in {self.debug_dir}). "
                "Build it first: (cd android && ./gradlew :app:assembleDebug)"
            )
        return apks[-1]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Repository root directory."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def adb_path() -> str:
    """Absolute path to the adb binary."""
    try:
        return resolve_adb()
    except HarnessError as exc:
        pytest.fail(str(exc))


@pytest.fixture(scope="session")
def phone(adb_path: str) -> Device:
    """Primary phone AVD (horizon_phone_api35): first online device."""
    try:
        serials = list_serials(adb_path)
    except HarnessError as exc:
        pytest.fail(str(exc))
    if not serials:
        pytest.fail(
            "No attached Android device. The suite never boots emulators -- "
            "start the primary AVD manually (orchestrator duty): "
            "emulator -avd horizon_phone_api35, then confirm it is listed by "
            "`adb devices` (serial emulator-5554 typical)."
        )
    return Device(adb=adb_path, serial=serials[0], role="phone(horizon_phone_api35)")


@pytest.fixture(scope="session")
def pin_device(adb_path: str, phone: Device) -> Device:
    """Second AVD (horizon_pin_only_35) for S02-T4; hard-fails if only one device.

    Identification: among online devices excluding the phone's serial, prefer
    one whose ``ro.product.device`` differs from the phone's; fall back to the
    first distinct serial (both custom AVDs can report the same product prop).
    """
    try:
        serials = list_serials(adb_path)
    except HarnessError as exc:
        pytest.fail(str(exc))
    others = [s for s in serials if s != phone.serial]
    if not others:
        pytest.fail(
            "S02-T4 requires TWO attached emulators: the phone AVD "
            "(horizon_phone_api35) and the PIN-only AVD (horizon_pin_only_35). "
            f"Only one device is attached ({phone.serial}). Start the second "
            "manually: emulator -avd horizon_pin_only_35"
        )
    phone_prop = get_prop(adb_path, phone.serial, "ro.product.device")
    chosen = next(
        (
            s
            for s in others
            if get_prop(adb_path, s, "ro.product.device") != phone_prop
        ),
        others[0],
    )
    return Device(adb=adb_path, serial=chosen, role="pin-only(horizon_pin_only_35)")


@pytest.fixture(scope="session")
def apk_paths(repo_root: Path) -> ApkLocator:
    """Locator for internal/debug APK build outputs."""
    return ApkLocator(repo_root)


@pytest.fixture(scope="session")
def gateway(repo_root: Path):
    """Reusable-or-spawned local gateway stub (HTTPS 127.0.0.1:8643)."""
    try:
        handle = start_gateway(repo_root)
    except HarnessError as exc:
        pytest.fail(str(exc))
    yield handle
    handle.stop()


@pytest.fixture
def fresh_app(phone: Device) -> Device:
    """Force-stop + cold start + settle; returns the (still locked) phone device.

    Function-scoped on purpose: every S02 case needs a genuinely fresh process
    state before it asserts.
    """
    phone.force_stop()
    time.sleep(0.5)
    try:
        phone.launch()
    except HarnessError as exc:
        pytest.fail(str(exc))
    time.sleep(SETTLE_SECONDS)
    return phone