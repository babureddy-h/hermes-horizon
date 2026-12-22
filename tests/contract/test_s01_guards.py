"""S01 (Epic 0) — privacy & build guards: frozen Sprint 1 contract cases.

Case IDs and behaviours are IMMUTABLE (Stage 3 contract, batch B001). Each
test maps 1:1 to a line in ``tests/approved/sprint1-b001.txt``; the verifier
matches those prefixes against junit testcase names. No skips, no xfails:
every missing prerequisite is a hard failure naming what is missing and the
command that would provide it.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from helpers.adb_utils import HarnessError, run_cmd

if TYPE_CHECKING:  # pragma: no cover - typing only
    from conftest import ApkLocator
    from helpers.adb_utils import Device
    from helpers.gateway_stub import GatewayHandle

GRADLE_TIMEOUT_S = 300  # long-running gradle calls cap at 300 s

#: C5: permissions that must never appear in any merged manifest.
FORBIDDEN_PERMS = (
    "android.permission.BIND_ACCESSIBILITY_SERVICE",
    "android.permission.SYSTEM_ALERT_WINDOW",
)

#: S01-T1 allowlist: the ONLY permissions any variant may request.
ALLOWED_PERMS = frozenset(
    {
        "android.permission.INTERNET",
        "android.permission.ACCESS_NETWORK_STATE",
        "android.permission.USE_BIOMETRIC",
        "android.permission.POST_NOTIFICATIONS",
    }
)

#: S01-T2 deny-list (case-insensitive, anywhere in the coordinate).
DENY_RE = re.compile(
    r"firebase|crashlytics|sentry|amplitude|mixpanel|appsflyer|segment|flurry|"
    r"umeng|adjust|branch\.io|appsflyer|mediance|admob|google-play-services|"
    r"play-services-analytics|facebook|adjust_sdk",
    re.IGNORECASE,
)

#: S01-T2 allowlist prefixes: anything not denied MUST start with one of these.
ALLOW_PREFIXES = (
    "androidx.",
    "com.google.dagger.",
    "javax.inject",
    "org.jetbrains.kotlin",
    "org.jetbrains.annotations",
    "com.squareup.okhttp3.",
    "com.squareup.moshi.",
    "com.squareup.",
    "org.java-websocket",
    "jakarta.",
    "org.reactivestreams",
    "io.coil-kt.",
    "org.jetbrains.compose.",
    # SQLCipher Community Edition — BSD-style license, local encrypted-database
    # engine, no network/telemetry capability; owner-sanctioned 2026-12-22
    # (Option 1). Group prefix matching coordinate form
    # "net.zetetic:sqlcipher-android:<v>" (style of "javax.inject" above).
    # Step 3.2:3 / Batch B002.
    "net.zetetic",
)

#: A resolved gradle coordinate: group:artifact:version.
COORD_RE = re.compile(r"([A-Za-z0-9_.\-]+):([A-Za-z0-9_.\-]+):([A-Za-z0-9_.\-]+)")

#: aapt2 xmltree attribute-line parsers.
_ATTR_NAME_RE = re.compile(r'A:\s+(?:http://schemas\.android\.com/apk/res/)?android:name\(0x[0-9a-fA-F]+\)\s*=\s*"([^"]+)"')
_APP_ATTR_RE = re.compile(r"A:\s+(?:http://schemas\.android\.com/apk/res/)?(android:[A-Za-z]+)\(0x[0-9a-fA-F]+\)\s*(?:=\s*)?(.*)")


# ---------------------------------------------------------------------------
# Static-analysis helpers (build-artifact inspection)
# ---------------------------------------------------------------------------


def _version_key(path: str) -> tuple:
    """Natural-sort key over build-tool version directories."""
    parts = re.findall(r"\d+", path)
    return tuple(int(p) for p in parts) if parts else (0,)


def _resolve_aapt2() -> str:
    """Locate aapt2 under $ANDROID_HOME/build-tools/*/aapt2 (newest first-match)."""
    home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    candidates = []
    if home:
        candidates = glob.glob(str(Path(home) / "build-tools" / "*" / "aapt2"))
    if not candidates:
        found = shutil.which("aapt2")
        if found:
            candidates = [found]
    if not candidates:
        raise HarnessError(
            "aapt2 not found under $ANDROID_HOME/build-tools/*/aapt2. Install "
            'the Android build-tools (sdkmanager "build-tools;35.0.0") or run '
            "scripts/setup_dev_test_env.sh, then re-run this suite."
        )
    candidates.sort(key=_version_key)
    return candidates[-1]


def _aapt2_xmltree(apk: Path) -> str:
    """``aapt2 dump xmltree <apk> --file AndroidManifest.xml`` as text."""
    aapt2 = _resolve_aapt2()
    proc = run_cmd(
        [aapt2, "dump", "xmltree", str(apk), "--file", "AndroidManifest.xml"],
        timeout=120,
    )
    if proc.returncode != 0:
        raise HarnessError(
            f"aapt2 dump xmltree failed for {apk}: "
            f"{((proc.stderr or '') + (proc.stdout or '')).strip()}"
        )
    return proc.stdout or ""


def _element_tag(line: str) -> str:
    """Element tag of an aapt2 xmltree ``E:`` line, e.g. ``E: uses-permission``."""
    return line.split("(", 1)[0].strip()


def _uses_permissions(xmltree: str) -> set:
    """All ``<uses-permission android:name=...>`` values in a manifest dump."""
    perms = set()
    inside = False
    for raw in xmltree.splitlines():
        line = raw.strip()
        if line.startswith("E:"):
            inside = _element_tag(line) == "E: uses-permission"
            continue
        if inside and line.startswith("A:"):
            m = _ATTR_NAME_RE.search(line)
            if m:
                perms.add(m.group(1))
    return perms


def _application_attrs(xmltree: str) -> dict:
    """Attributes of the ``<application>`` element, name -> raw value payload."""
    attrs = {}
    inside = False
    for raw in xmltree.splitlines():
        line = raw.strip()
        if line.startswith("E:"):
            inside = _element_tag(line) == "E: application"
            continue
        if inside and line.startswith("A:"):
            m = _APP_ATTR_RE.match(line)
            if m:
                attrs[m.group(1)] = m.group(2)
    return attrs


def _bool_value(raw: str):
    """Normalise an aapt2 boolean attribute payload to True/False, or None.

    Tolerates the renderings aapt2 produces across versions: bare ``true`` /
    ``false``, ``(Raw: "false")`` decorations, and hex ``0x0`` / ``0x1``.
    """
    value = (raw or "").strip()
    quoted = re.search(r'"([^"]*)"', value)
    token = (quoted.group(1) if quoted else value).strip().strip('"').lower()
    if token in ("false", "0x0", "0"):
        return False
    if token in ("true", "0x1", "1"):
        return True
    return None


def _gradlew(repo_root: Path) -> Path:
    gradlew = repo_root / "android" / "gradlew"
    if not gradlew.is_file():
        raise HarnessError(
            f"{gradlew} not found — the Android project (android/ with Gradle "
            "wrapper) must be implemented by the build tool before S01-T2 can run."
        )
    return gradlew


def _resolved_coordinates(output: str) -> set:
    """Resolved ``group:artifact:version`` coordinates from gradle dependency tree.

    Skips ``(*)``/`(c)`/`(n)` markers and ``project :`` lines per the frozen
    encoding (test configurations are excluded structurally: we only ever ask
    for *RuntimeClasspath configurations).
    """
    coords = set()
    for line in output.splitlines():
        if any(marker in line for marker in ("(*)", "(c)", "(n)", "project :")):
            continue
        m = COORD_RE.search(line)
        if m:
            coords.add(f"{m.group(1)}:{m.group(2)}:{m.group(3)}")
    return coords


def _gradle_dependencies(repo_root: Path, configuration: str) -> set:
    """Run ``gradlew -q :app:dependencies --configuration <cfg>``; return coords."""
    gradlew = _gradlew(repo_root)
    proc = run_cmd(
        [str(gradlew), "-q", ":app:dependencies", f"--configuration={configuration}"],
        cwd=str(repo_root / "android"),
        timeout=GRADLE_TIMEOUT_S,
    )
    if proc.returncode != 0:
        tail = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
        raise HarnessError(
            f"`:app:dependencies --configuration {configuration}` failed "
            f"(rc={proc.returncode}); output tail:\n{tail}"
        )
    coords = _resolved_coordinates(proc.stdout or "")
    if not coords:
        raise HarnessError(
            f"dependency-tree audit parsed ZERO coordinates for {configuration}; "
            "gradle output was unexpected (is :app implemented and resolvable?)."
        )
    return coords


# ---------------------------------------------------------------------------
# Frozen cases
# ---------------------------------------------------------------------------


def test_S01_T1_manifest_no_forbidden_permissions(apk_paths: "ApkLocator") -> None:
    """S01-T1: merged manifests expose zero accessibility/alert-window powers.

    Verbatim contract: "Inspect merged Android manifest across ``debug`` and
    ``internal`` variants -> zero ``BIND_ACCESSIBILITY_SERVICE`` or
    ``SYSTEM_ALERT_WINDOW`` permissions present."

    Encoding: ``$ANDROID_HOME/build-tools/*/aapt2 dump xmltree <apk> --file
    AndroidManifest.xml`` for BOTH ``app-debug.apk`` (assembleDebug output)
    and the internal APK. Assert neither forbidden permission appears; assert
    the full uses-permission set is a subset of {INTERNET, ACCESS_NETWORK_STATE,
    USE_BIOMETRIC, POST_NOTIFICATIONS}. Missing APK/aapt2 => hard FAIL naming
    the missing prerequisite and the assemble command that provides it.
    """
    try:
        debug_apk = apk_paths.debug
        internal_apk = apk_paths.internal
        debug_tree = _aapt2_xmltree(debug_apk)
        internal_tree = _aapt2_xmltree(internal_apk)
    except HarnessError as exc:
        pytest.fail(str(exc))

    for variant, tree in (("debug", debug_tree), ("internal", internal_tree)):
        for perm in FORBIDDEN_PERMS:
            assert perm not in tree, (
                f"S01-T1 [{variant}]: forbidden permission {perm} present in "
                f"merged AndroidManifest.xml (C5 privacy boundary violated)"
            )
        perms = _uses_permissions(tree)
        extra = sorted(perms - ALLOWED_PERMS)
        assert not extra, (
            f"S01-T1 [{variant}]: uses-permission set exceeds the frozen "
            f"allowlist {{INTERNET, ACCESS_NETWORK_STATE, USE_BIOMETRIC, "
            f"POST_NOTIFICATIONS}}; unexpected: {extra}"
        )


def test_S01_T2_dependency_audit_no_analytics_or_telemetry(repo_root: Path) -> None:
    """S01-T2: Gradle dependency audit finds zero analytics/telemetry/ad SDKs.

    Verbatim contract: "Run Gradle dependency tree audit -> zero analytics,
    telemetry, crash-reporter, or ad SDKs resolved."

    Encoding: run ``android/gradlew -q :app:dependencies`` for BOTH
    ``internalRuntimeClasspath`` and ``debugRuntimeClasspath``; parse resolved
    ``group:artifact`` coordinates (skipping ``(*)``/project lines; test
    configurations are excluded by construction). Apply the frozen DENY-list
    regex (firebase|crashlytics|sentry|amplitude|mixpanel|appsflyer|segment|
    flurry|umeng|adjust|branch.io|mediance|admob|google-play-services|
    play-services-analytics|facebook|adjust_sdk) and require every remaining
    coordinate to start with an ALLOWLIST prefix (policy: no third-party
    SDKs). Any violation => FAIL naming the coordinate. Gradle timeout 300 s.
    """
    try:
        coords = set()
        for configuration in ("internalRuntimeClasspath", "debugRuntimeClasspath"):
            coords |= _gradle_dependencies(repo_root, configuration)
    except HarnessError as exc:
        pytest.fail(str(exc))

    denied = sorted(c for c in coords if DENY_RE.search(c))
    assert not denied, (
        "S01-T2: analytics/telemetry/crash-reporter/ad SDK(s) resolved "
        f"(G1 privacy boundary violated): {denied}"
    )

    off_allowlist = sorted(
        c for c in coords if not c.startswith(ALLOW_PREFIXES)
    )
    assert not off_allowlist, (
        "S01-T2: resolved coordinate(s) outside the frozen allowlist — policy "
        f"is no third-party SDKs: {off_allowlist}"
    )


def test_S01_T3_internal_build_backup_and_debuggable_off(apk_paths: "ApkLocator") -> None:
    """S01-T3: internal build config forbids backup and debuggable.

    Verbatim contract: "Verify ``android:allowBackup=\"false\"`` and
    ``debuggable=\"false\"`` in ``internal`` release build config."

    Encoding: aapt2 dump xmltree of the internal APK manifest: assert
    ``android:allowBackup`` is present with a false value (tolerating bare
    ``false``, ``(Raw: "false")`` and ``0x0`` renderings), and assert
    ``android:debuggable`` is absent-or-false (AGP injects debuggable=true
    only for debug builds). Missing APK/aapt2 => hard FAIL with build hint.
    """
    try:
        internal_apk = apk_paths.internal
        tree = _aapt2_xmltree(internal_apk)
    except HarnessError as exc:
        pytest.fail(str(exc))

    attrs = _application_attrs(tree)
    assert "android:allowBackup" in attrs, (
        "S01-T3: android:allowBackup attribute absent from the internal "
        "manifest's <application> element — it must be explicitly false"
    )
    backup_val = _bool_value(attrs["android:allowBackup"])
    assert backup_val is False, (
        f"S01-T3: android:allowBackup must be false, got raw value "
        f"{attrs['android:allowBackup']!r}"
    )

    if "android:debuggable" in attrs:
        dbg_val = _bool_value(attrs["android:debuggable"])
        assert dbg_val is not True, (
            "S01-T3: android:debuggable must be absent-or-false in the "
            f"internal build, got raw value {attrs['android:debuggable']!r}"
        )


def test_S01_T4_tests_directory_immutable_guard(repo_root: Path) -> None:
    """S01-T4: pipeline edit attempts on tests/ are rejected by the guard.

    Verbatim contract: "Simulate a build-pipeline edit attempt to ``tests/``
    -> pre-commit/CI guard rejects modification and exits non-zero."

    Encoding: the guard is ``scripts/check-tests-immutable.sh`` (implemented
    by the build tool; supports ``--staged`` mode checking staged files and
    honours env ``ALLOW_OWNER_TEST_EDIT=1``). This test clones the repo to a
    temp dir (``git clone --local``), appends a comment line to a file under
    ``tests/contract/``, stages it, and runs the guard => expect non-zero
    exit and stderr mentioning tests/ immutable. Re-runs with
    ``ALLOW_OWNER_TEST_EDIT=1`` => expect exit 0. Then stages a NON-tests
    change => expect exit 0. Uses tempfile/subprocess only; the real tree is
    never mutated. Guard script missing => FAIL. Note: relies on the repo
    having git history (normal once the build tool lands code); an uncommitted
    harness file is copied into the clone so the simulated edit is always
    genuine.
    """
    guard_rel = Path("scripts/check-tests-immutable.sh")
    if not (repo_root / guard_rel).is_file():
        pytest.fail(
            f"{guard_rel} is missing — the build tool must implement the "
            "immutable-tests guard script (--staged mode, honoring "
            "ALLOW_OWNER_TEST_EDIT=1) before S01-T4 can pass."
        )
    if shutil.which("git") is None:
        pytest.fail("S01-T4 requires git on PATH to simulate the pipeline edit.")

    target_rel = Path("tests/contract/__init__.py")
    with tempfile.TemporaryDirectory(prefix="horizon-immutable-guard-") as tmp:
        clone = Path(tmp) / "clone"
        proc = run_cmd(
            ["git", "clone", "--local", str(repo_root), str(clone)], timeout=300
        )
        if proc.returncode != 0:
            pytest.fail(
                f"`git clone --local` failed: {((proc.stderr or '') + (proc.stdout or '')).strip()}"
            )

        # Ensure the clone has a tests/contract file to edit (HEAD may predate
        # the harness if it is not committed yet); copy it in so the staged
        # edit below is genuine in either world.
        target = clone / target_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copyfile(repo_root / target_rel, target)
        with target.open("a", encoding="utf-8") as fh:
            fh.write("\n# qa immutability probe (temporary clone only)\n")
        proc = run_cmd(["git", "add", str(target_rel)], cwd=str(clone), timeout=60)
        if proc.returncode != 0:
            pytest.fail(f"git add of the probe edit failed: {proc.stderr.strip()}")

        # 1) Guard must REJECT the staged tests/ edit (non-zero, stderr names it).
        proc = run_cmd(
            ["bash", str(guard_rel), "--staged"], cwd=str(clone), timeout=120
        )
        assert proc.returncode != 0, (
            "S01-T4: guard ACCEPTED a staged edit under tests/ — the immutable "
            "boundary is not enforced"
        )
        stderr_l = (proc.stderr or "").lower()
        assert "tests" in stderr_l and "immutable" in stderr_l, (
            "S01-T4: guard exited non-zero but stderr does not mention "
            f"tests/ immutable; stderr was: {proc.stderr!r}"
        )

        # 2) Owner override must permit the same staged edit.
        env = dict(os.environ)
        env["ALLOW_OWNER_TEST_EDIT"] = "1"
        proc = run_cmd(
            ["bash", str(guard_rel), "--staged"], cwd=str(clone), env=env, timeout=120
        )
        assert proc.returncode == 0, (
            "S01-T4: guard rejected the staged tests/ edit even with "
            f"ALLOW_OWNER_TEST_EDIT=1; output: "
            f"{((proc.stdout or '') + (proc.stderr or ''))[-1000:]}"
        )

        # 3) A staged NON-tests change must pass without any override.
        run_cmd(["git", "reset", "-q", "HEAD", "--", "tests/"], cwd=str(clone), timeout=60)
        outside = clone / "qa_probe_outside_tests.txt"
        outside.write_text("probe\n", encoding="utf-8")
        proc = run_cmd(["git", "add", outside.name], cwd=str(clone), timeout=60)
        if proc.returncode != 0:
            pytest.fail(f"git add of the non-tests probe failed: {proc.stderr.strip()}")
        proc = run_cmd(
            ["bash", str(guard_rel), "--staged"], cwd=str(clone), timeout=120
        )
        assert proc.returncode == 0, (
            "S01-T4: guard rejected a staged change OUTSIDE tests/ — it must "
            f"only police tests/; output: "
            f"{((proc.stdout or '') + (proc.stderr or ''))[-1000:]}"
        )


def test_S01_T5_independent_qa_runner_execution(
    repo_root: Path, gateway: "GatewayHandle", phone: "Device", apk_paths: "ApkLocator"
) -> None:
    """S01-T5: the independent QA runner executes the immutable case IDs.

    Verbatim contract: "Invoke independent QA runner (``qa_tool !=
    build_tool``) against built APK + Mac gateway -> executes immutable
    ``tests/`` IDs and emits pass/fail report."

    Encoding: the runner is ``scripts/run_qa_suite.sh`` (build tool implements
    it). Assertions: (a) exists + executable bit; (b) ``--list-cases`` prints
    exactly the 14 case function names listed in
    ``tests/approved/sprint1-b001.txt`` (set comparison); (c) ``--plan
    --report <tmpfile>`` exits 0 when the environment is ready (APK present,
    gateway /healthz reachable over https, at least one adb device) and the
    report contains all 14 case IDs — the fixtures guarantee gateway+device
    here, the APK accessor guarantees the artifact, so the case goes green
    only when everything is in place; incomplete environments must make the
    script exit non-zero with reasons; (d) binding record ``ci/tool-binding.txt``
    exists with lines ``build_tool=agy`` and ``qa_tool=opencode-worker``, the
    two values different.
    """
    runner = repo_root / "scripts" / "run_qa_suite.sh"
    if not runner.is_file():
        pytest.fail(
            "scripts/run_qa_suite.sh is missing — the build tool must "
            "implement the independent QA runner (--list-cases, --plan "
            "--report) before S01-T5 can pass."
        )
    if not os.access(runner, os.X_OK):
        pytest.fail(f"{runner} exists but is not executable: chmod +x it")

    approved_file = repo_root / "tests" / "approved" / "sprint1-b001.txt"
    if not approved_file.is_file():
        pytest.fail(f"{approved_file} is missing — the approved case list is required.")
    approved = [
        ln.strip()
        for ln in approved_file.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(approved) == 14, (
        f"approved list must hold exactly 14 case IDs, found {len(approved)}"
    )

    # (b) --list-cases must print exactly the approved function names.
    proc = run_cmd(["bash", str(runner), "--list-cases"], cwd=str(repo_root), timeout=120)
    if proc.returncode != 0:
        pytest.fail(
            f"run_qa_suite.sh --list-cases exited {proc.returncode}: "
            f"{((proc.stdout or '') + (proc.stderr or ''))[-1000:]}"
        )
    printed = {ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()}
    assert printed == set(approved), (
        "S01-T5: --list-cases output does not match "
        f"tests/approved/sprint1-b001.txt; diff: {sorted(printed ^ set(approved))}"
    )

    # (c) --plan with a fully prepared environment must exit 0 and report all IDs.
    try:
        internal_apk = apk_paths.internal  # noqa: F841 - presence is the point
    except HarnessError as exc:
        pytest.fail(str(exc))
    with tempfile.TemporaryDirectory(prefix="horizon-qa-plan-") as td:
        report_path = Path(td) / "qa-report.txt"
        proc = run_cmd(
            ["bash", str(runner), "--plan", "--report", str(report_path)],
            cwd=str(repo_root),
            timeout=300,
        )
        assert proc.returncode == 0, (
            "S01-T5: run_qa_suite.sh --plan exited non-zero. The environment "
            "must be ready (internal APK built, gateway /healthz healthy on "
            "https://127.0.0.1:8643, >=1 adb device); script output: "
            f"{((proc.stdout or '') + (proc.stderr or ''))[-2000:]}"
        )
        report_text = (
            report_path.read_text(encoding="utf-8", errors="replace")
            if report_path.is_file()
            else ""
        )
        missing = [cid for cid in approved if cid not in report_text]
        assert not missing, (
            f"S01-T5: plan report does not contain all 14 case IDs; missing: "
            f"{missing}"
        )

    # (d) Binding record: qa_tool != build_tool, values pinned by the story.
    binding = repo_root / "ci" / "tool-binding.txt"
    if not binding.is_file():
        pytest.fail(
            f"{binding} is missing — the build/QA tool binding record "
            "(lines build_tool=agy and qa_tool=opencode-worker) is required."
        )
    kv = {}
    for ln in binding.read_text(encoding="utf-8").splitlines():
        if "=" in ln:
            k, _, v = ln.partition("=")
            kv[k.strip()] = v.strip()
    assert kv.get("build_tool") == "agy", (
        f"S01-T5: ci/tool-binding.txt must contain 'build_tool=agy', got "
        f"{kv.get('build_tool')!r}"
    )
    assert kv.get("qa_tool") == "opencode-worker", (
        f"S01-T5: ci/tool-binding.txt must contain 'qa_tool=opencode-worker', "
        f"got {kv.get('qa_tool')!r}"
    )
    assert kv["build_tool"] != kv["qa_tool"], (
        "S01-T5: qa_tool must differ from build_tool (independence requirement)"
    )