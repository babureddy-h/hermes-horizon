"""Private interface allowlist (Step 3.2:2 / Batch B002, R-008)."""

from ipaddress import ip_address, ip_network

_DEFAULT_HOST = "127.0.0.1"
_LAN_RANGES = tuple(
    ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)
_MESH_RANGE = ip_network("100.64.0.0/10")


def resolve_bind_host(mesh_enabled: bool, requested: str | None) -> str:
    """Resolve an explicit private bind address, falling back to IPv4 loopback."""
    if requested is None:
        return _DEFAULT_HOST
    try:
        address = ip_address(requested)
    except ValueError:
        return _DEFAULT_HOST
    if address.is_loopback or any(address in network for network in _LAN_RANGES):
        return str(address)
    if mesh_enabled and address in _MESH_RANGE:
        return str(address)
    return _DEFAULT_HOST
