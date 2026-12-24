"""Fixtures for Batch B004 / Feature F03 (S19-S23, Access Control).

Hard-fail everywhere: missing prerequisites become HarnessError -> pytest.fail,
never a skip.  Every spawned gateway/panel stack and every adb reverse mapping
is torn down after each test.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import pytest

B004_DIR = Path(__file__).resolve().parent
TESTS_DIR = B004_DIR.parent
REPO_ROOT = TESTS_DIR.parent

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from helpers.adb_utils import (  # noqa: E402
    Device,
    HarnessError,
    list_serials,
    resolve_adb,
    run_cmd,
)
from helpers.b003_ui import AppSession, remove_reverse  # noqa: E402
from helpers.b004_identity import IdentityStack  # noqa: E402


class IdentityFactory:
    """Callable factory tracking every IdentityStack for teardown."""

    def __init__(self, repo_root: Path, tmp_path: Path) -> None:
        self.repo_root = repo_root
        self.tmp_path = tmp_path
        self.stacks: list = []

    def __call__(
        self,
        fixture: Optional[dict] = None,
        env: Optional[dict] = None,
    ) -> IdentityStack:
        stack = IdentityStack(
            self.repo_root,
            self.tmp_path,
            fixture_dict=fixture,
            env_overrides=env,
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


def _best_effort_remove_reverses(port: int) -> None:
    try:
        adb = resolve_adb()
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


@pytest.fixture
def identity_factory(repo_root: Path, tmp_path: Path) -> IdentityFactory:
    factory = IdentityFactory(repo_root, tmp_path)
    yield factory
    for stack in list(factory.stacks):
        _best_effort_remove_reverses(stack.port)
        try:
            stack.stop()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass


@pytest.fixture
def identity_stack(identity_factory: IdentityFactory) -> IdentityStack:
    return identity_factory()


@pytest.fixture
def app_session(phone: Device, repo_root: Path) -> AppSession:
    """Bare B003 AppSession bound to the phone (UI tests call B004 flows)."""
    return AppSession(phone, repo_root)
