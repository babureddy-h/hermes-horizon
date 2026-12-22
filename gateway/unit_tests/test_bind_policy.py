"""Private bind matrix (Step 3.2:2 / Batch B002, R-008)."""

from ipaddress import ip_address

import pytest

from horizon_gateway.bind_policy import resolve_bind_host


@pytest.mark.parametrize(
    ("enabled", "requested", "expected"),
    [
        (False, None, "127.0.0.1"),
        (True, None, "127.0.0.1"),
        (False, "127.0.0.2", "127.0.0.2"),
        (False, "::1", "::1"),
        (False, "10.2.3.4", "10.2.3.4"),
        (False, "172.31.2.3", "172.31.2.3"),
        (False, "192.168.1.5", "192.168.1.5"),
        (False, "100.64.0.1", "127.0.0.1"),
        (True, "100.127.255.254", "100.127.255.254"),
        (False, "fc00::5", "fc00::5"),
        (True, "fd7a:115c:a1e0::5", "fd7a:115c:a1e0::5"),
        (True, "0.0.0.0", "127.0.0.1"),
        (True, "::", "127.0.0.1"),
        (True, "8.8.8.8", "127.0.0.1"),
        (True, "2001:4860::1", "127.0.0.1"),
        (True, "169.254.1.2", "127.0.0.1"),
        (True, "invalid", "127.0.0.1"),
    ],
)
def test_resolve_bind_host(enabled: bool, requested: str | None, expected: str) -> None:
    result = resolve_bind_host(enabled, requested)
    assert str(ip_address(result)) == expected
