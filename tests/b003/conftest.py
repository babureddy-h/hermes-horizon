"""Fixtures for Batch B003 / Feature F02 (S11-S18).

Hard-fail everywhere: no skips, no xfails. Gateways and devices are cleaned up
on teardown.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import pytest

B003_DIR = Path(__file__).resolve().parent
TESTS_DIR = B003_DIR.parent
REPO_ROOT = TESTS_DIR.parent

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from helpers.adb_utils import (  # noqa: E402
    Device,
    HarnessError,
    list_serials,
    resolve_adb,
)
from helpers.b003_gateway import FixtureGateway, make_gateway  # noqa: E402
from helpers.b003_ui import AppSession, remove_reverse  # noqa: E402


class GatewayFactory:
    """Callable factory that tracks every spawned gateway for teardown."""

    def __init__(self, repo_root: Path, tmp_path: Path) -> None:
        self.repo_root = repo_root
        self.tmp_path = tmp_path
        self.gateways: list = []

    def __call__(
        self, fixture_dict: dict, env_overrides: Optional[dict] = None
    ) -> FixtureGateway:
        try:
            gateway = make_gateway(
                self.repo_root, self.tmp_path, fixture_dict, env_overrides
            )
        except HarnessError as exc:
            pytest.fail(str(exc))
        self.gateways.append(gateway)
        return gateway


def _best_effort_remove_reverses(port: int) -> None:
    try:
        adb = resolve_adb()
        serials = list_serials(adb)
    except HarnessError:
        return
    from helpers.adb_utils import run_cmd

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
def gateway_factory(repo_root: Path, tmp_path: Path) -> GatewayFactory:
    factory = GatewayFactory(repo_root, tmp_path)
    yield factory
    for gateway in list(factory.gateways):
        _best_effort_remove_reverses(gateway.port)
        gateway.stop()


@pytest.fixture
def app(phone: Device, repo_root: Path, gateway_factory: GatewayFactory) -> AppSession:
    session = AppSession(phone, repo_root)
    yield session
    for gateway in list(getattr(gateway_factory, "gateways", [])):
        remove_reverse(phone, gateway.port)
        gateway.stop()


@pytest.fixture
def wait_healthz():
    def _wait(gateway: FixtureGateway, timeout: float = 30.0) -> bool:
        gateway.wait_ready(timeout=timeout)
        return True

    return _wait
