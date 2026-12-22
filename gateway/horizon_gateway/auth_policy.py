"""Pure bearer-token policy for the gateway (mirrors the Android lockout contract).

The expected token comes ONLY from the HORIZON_GATEWAY_BEARER environment variable.
If it is unset or empty the policy fails closed. Tokens are never logged or echoed.
"""

from __future__ import annotations

import hmac
import os
import re

BEARER_ENV = "HORIZON_GATEWAY_BEARER"
_SCHEME = "bearer"
_BEARER_PATTERN = re.compile(r"[A-Za-z0-9._~+/\-]+=*")


def expected_token() -> str | None:
    """Return the configured token, or None (fail closed) when unset/empty."""
    value = os.environ.get(BEARER_ENV, "")
    return value if value else None


def extract_bearer(authorization_header: str | None) -> str | None:
    """Parse ``Bearer <token>`` (scheme is case-insensitive); None if missing/malformed."""
    if not authorization_header:
        return None
    parts = authorization_header.strip().split(None, 1)
    if len(parts) != 2:
        return None
    scheme, credential = parts
    credential = credential.strip()
    if scheme.lower() != _SCHEME or _BEARER_PATTERN.fullmatch(credential) is None:
        return None
    return credential


def is_authorized(provided: str | None, expected: str | None) -> bool:
    """Constant-time comparison; denies when either side is missing or empty."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
