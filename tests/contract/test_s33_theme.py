"""S33 (Epic 0) — DC-1 theme tokens: frozen Sprint 1 contract cases.

Case IDs and behaviours are IMMUTABLE (Stage 3 contract, batch B001). Each
test maps 1:1 to a line in ``tests/approved/sprint1-b001.txt``. No skips, no
xfails: a missing ``dumpTokens`` task, JSON dump or gate script is a hard
failure naming what is missing. Gradle calls are capped at 300 s.
"""

from __future__ import annotations

import json
import os
import re
import warnings
from pathlib import Path

import pytest

from helpers.adb_utils import HarnessError, run_cmd

GRADLE_TIMEOUT_S = 300  # long-running gradle calls cap at 300 s

TOKENS_JSON_REL = Path("android/core/design/build/tokens/theme-tokens.json")
DUMP_TOKENS_TASK = ":core:design:dumpTokens"
THEME_GATE_REL = Path("scripts/check-theme-tokens.sh")

#: Frozen Dusk-preset values keyed by the exact snake_case role names pinned by
#: the build prompt. Colour roles accept #RRGGBB/#AARRGGBB hex and rgba()
#: forms; numeric radii tolerate unit suffixes; ``pill`` is a literal string.
FROZEN_VALUES = {
    "bg": "#0A0D13",
    "surface_s0": "#0E121A",
    "surface_s1": "#141A25",
    "surface_s2": "#1A2130",
    "surface_s3": "#212A3B",
    "surface_s4": "#2B3548",
    "hairline": "rgba(255,255,255,0.07)",
    "hairline_strong": "rgba(255,255,255,0.13)",
    "ink": "#EAEEF6",
    "ink_muted": "#A9B1C3",
    "ink_faint": "#737C90",
    "primary": "#FFAE83",
    "primary_dim": "#FFC7A8",
    "on_primary": "#401905",
    "primary_container": "rgba(255,174,131,0.16)",
    "primary_container_strong": "rgba(255,174,131,0.28)",
    "success": "#7BE0B0",
    "success_container": "rgba(123,224,176,0.14)",
    "warning": "#F2C14E",
    "warning_container": "rgba(242,193,78,0.13)",
    "warning_ink": "#F6D998",
    "danger": "#FF8FA3",
    "danger_container": "rgba(255,143,163,0.14)",
    "radius_phone": "46",
    "radius_sheet": "28",
    "radius_card": "20",
    "radius_field": "14",
    "radius_button": "pill",
}

#: Roles that only need to be present with a non-empty value.
PRESENT_ONLY_ROLES = ("elevation_low", "elevation_mid", "elevation_phone", "font_body", "font_mono")

ALL_REQUIRED_ROLES = tuple(FROZEN_VALUES) + PRESENT_ONLY_ROLES

_RGBA_RE = re.compile(
    r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([0-9]*\.?[0-9]+)\s*)?\)",
    re.IGNORECASE,
)
_HEX_RE = re.compile(r"^#?(?:0[xX])?([0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_NUM_RE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)(?:\s*(?:dp|sp|px|dip))?$", re.IGNORECASE)


def _normalize_color(value: object):
    """Canonicalise a colour to (r, g, b, a-float); None when unrecognised.

    Accepts ``#RGB``-family hex with or without ``#``/``0x`` (6-digit treated
    as opaque; 8-digit ``#AARRGGBB`` keeps its alpha) and ``rgb()``/``rgba()``
    strings. Hex comparison is case-insensitive per the frozen encoding.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    m = _RGBA_RE.fullmatch(text)
    if m:
        alpha = float(m.group(4)) if m.group(4) is not None else 1.0
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)), alpha)
    m = _HEX_RE.match(text)
    if m:
        h = m.group(1).lower()
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        return (int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16), int(h[0:2], 16) / 255.0)
    return None


def _colors_equal(expected: str, actual: object) -> bool:
    """True when expected and actual denote the same colour (alpha ±0.01)."""
    exp = _normalize_color(expected)
    act = _normalize_color(actual if isinstance(actual, str) else str(actual))
    if exp is None or act is None:
        return False
    return exp[:3] == act[:3] and abs(exp[3] - act[3]) <= 0.01


def _number_value(value: object):
    """Parse a numeric token (optionally ``.dp``/``.sp``/``px``-suffixed)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = _NUM_RE.match(value.strip())
        if m:
            return float(m.group(1))
    return None


def _is_non_empty(value: object) -> bool:
    """Presence check for roles that only need a non-empty value."""
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    if isinstance(value, (list, tuple, dict)):
        return len(value) > 0
    return True


def _run_dump_tokens(repo_root: Path) -> dict:
    """Run ``android/gradlew -q :core:design:dumpTokens`` and load the JSON.

    Raises HarnessError when gradlew/task/JSON is missing or the task fails
    (including a clean message when the task itself does not exist).
    """
    gradlew = repo_root / "android" / "gradlew"
    if not gradlew.is_file():
        raise HarnessError(
            f"{gradlew} not found — the Android project must exist before "
            f"S33-T1 can run."
        )
    proc = run_cmd(
        [str(gradlew), "-q", DUMP_TOKENS_TASK],
        cwd=str(repo_root / "android"),
        timeout=GRADLE_TIMEOUT_S,
    )
    if proc.returncode != 0:
        tail = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
        raise HarnessError(
            f"`{DUMP_TOKENS_TASK}` failed (rc={proc.returncode}); the build "
            f"tool must add this task writing {TOKENS_JSON_REL}; output tail:\n{tail}"
        )
    tokens_path = repo_root / TOKENS_JSON_REL
    if not tokens_path.is_file():
        raise HarnessError(
            f"{TOKENS_JSON_REL} was not produced by {DUMP_TOKENS_TASK}."
        )
    try:
        data = json.loads(tokens_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HarnessError(f"{tokens_path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HarnessError(
            f"{tokens_path} must be a flat map of role -> value, got {type(data).__name__}"
        )
    return data


def test_S33_T1_dusk_tokens_complete_and_exact(repo_root: Path) -> None:
    """S33-T1: every semantic role resolves through the frozen Dusk tokens.

    Verbatim contract: "Token completeness: every semantic role used by
    F01–F07 screens resolves through the token layer; no screen may fall back
    to hardcoded values."

    Encoding: the build tool adds a Gradle task ``:core:design:dumpTokens``
    writing ``android/core/design/build/tokens/theme-tokens.json`` — a flat
    map of semantic role -> value for the frozen Dusk preset. Run the task
    (subprocess, cwd=android, 300 s cap), load the JSON, assert EVERY required
    role is present with a non-empty value, and assert the exact frozen
    values for the colour/radius roles (hex case-insensitive, tolerating
    ``#AARRGGBB`` and ``rgba()`` forms; containers may be rgba strings).
    Role-name keys are the exact snake_case names pinned by the build prompt.
    Missing dumpTokens task or JSON => FAIL. Extra unknown roles => WARN only.
    """
    try:
        tokens = _run_dump_tokens(repo_root)
    except HarnessError as exc:
        pytest.fail(str(exc))

    # Extra roles are tolerated with a warning (contract: WARN only).
    unknown = sorted(set(tokens) - set(ALL_REQUIRED_ROLES))
    if unknown:
        warnings.warn(
            f"S33-T1: token dump contains {len(unknown)} role(s) outside the "
            f"frozen schema (warn only, not failing): {unknown}"
        )

    missing = [role for role in ALL_REQUIRED_ROLES if role not in tokens]
    empty = [
        role
        for role in ALL_REQUIRED_ROLES
        if role in tokens and not _is_non_empty(tokens[role])
    ]
    assert not missing, (
        f"S33-T1: token dump is missing required semantic role(s): {missing}"
    )
    assert not empty, (
        f"S33-T1: token dump has empty value(s) for required role(s): {empty}"
    )

    mismatches = []
    for role, expected in FROZEN_VALUES.items():
        actual = tokens.get(role)
        if expected.startswith("#") or expected.lower().startswith("rgba"):
            ok = _colors_equal(expected, actual)
        elif expected == "pill":
            ok = isinstance(actual, str) and actual.strip().lower() == "pill"
        else:
            exp_num = _number_value(expected)
            act_num = _number_value(actual)
            ok = exp_num is not None and act_num is not None and exp_num == act_num
        if not ok:
            mismatches.append(f"{role}: expected {expected!r}, got {actual!r}")
    assert not mismatches, (
        "S33-T1: token values diverge from the frozen Dusk preset:\n  "
        + "\n  ".join(mismatches)
    )


def test_S33_T2_theme_hardcode_gate_script_wired(repo_root: Path) -> None:
    """S33-T2: the no-hardcoded-colour CI gate exists and behaves correctly.

    Verbatim contract: "No-hardcoded-colour CI gate wired into the S01
    static-check harness."

    Encoding: the gate is ``scripts/check-theme-tokens.sh`` (build tool
    implements). Modes: ``--check`` scans ``android/feature/**/src/main/**/*.kt``
    + ``android/app/src/main/**/*.kt`` for hardcoded UI styling (``Color(0x``,
    ``Color.[A-Z]`` named colours, ``"#[0-9a-fA-F]{3,8}"``, numeric
    ``.sp``/``.dp`` literals in those files, ``CornerRadii(``, ``Typography(``
    constructions), excluding ``android/core/design/**`` and any
    ``**/test/**``. Self-test mode ``--self-test`` must create temp
    violation+clean fixtures, run the detector on them, and verify violations
    are caught and clean code passes (exit 0 iff detector behaves). Test
    assertions: (a) script exists + executable; (b) ``--check`` exits 0
    (Sprint 1 UI code is token-clean); (c) ``--self-test`` exits 0. Script
    missing => FAIL.
    """
    gate = repo_root / THEME_GATE_REL
    if not gate.is_file():
        pytest.fail(
            f"{THEME_GATE_REL} is missing — the build tool must implement the "
            "no-hardcoded-colour gate (--check and --self-test modes) before "
            "S33-T2 can pass."
        )
    if not os.access(gate, os.X_OK):
        pytest.fail(f"{gate} exists but is not executable: chmod +x it")

    proc = run_cmd(["bash", str(THEME_GATE_REL), "--check"], cwd=str(repo_root), timeout=GRADLE_TIMEOUT_S)
    assert proc.returncode == 0, (
        "S33-T2: check-theme-tokens.sh --check exited non-zero — Sprint 1 UI "
        "code must be token-clean; output: "
        f"{((proc.stdout or '') + (proc.stderr or ''))[-2000:]}"
    )

    proc = run_cmd(["bash", str(THEME_GATE_REL), "--self-test"], cwd=str(repo_root), timeout=GRADLE_TIMEOUT_S)
    assert proc.returncode == 0, (
        "S33-T2: check-theme-tokens.sh --self-test exited non-zero — the "
        "detector's own fixture self-test must pass; output: "
        f"{((proc.stdout or '') + (proc.stderr or ''))[-2000:]}"
    )