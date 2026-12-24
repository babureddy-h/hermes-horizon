"""Bearer header parsing for device authentication."""

from __future__ import annotations

import re

_SCHEME = "bearer"
_BEARER_PATTERN = re.compile(r"[A-Za-z0-9._~+/\-]+=*")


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
