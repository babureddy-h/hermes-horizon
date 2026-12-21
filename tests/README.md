# Sprint 1 Immutable Test Contract — Hermes Horizon (prj-2612-04)

Stage 3 frozen contract for Epic 0 / batch B001. These pytest cases are the
**QA-side specification**: they were written before any implementation exists
and must FAIL on an empty repo (correct red state) and PASS once the build
tool (`agy`) implements the Android app, the Mac gateway stub and the QA tooling.

Ownership: maintained by agent `qa` (`opencode-worker`), which is deliberately
NOT the build tool (`agy`) — see `ci/tool-binding.txt` (checked by S01-T5).
The `tests/` tree is **immutable** for the build pipeline; edits require the
owner override (`ALLOW_OWNER_TEST_EDIT=1`) and are policed by
`scripts/check-tests-immutable.sh` (exercised by S01-T4).

## The 14 frozen cases

Listed 1:1 in [`approved/sprint1-b001.txt`](approved/sprint1-b001.txt)
(full function names, which double as the verifier's junit-name prefixes).

| Case | Function | Proves |
| --- | --- | --- |
| S01-T1 | `test_S01_T1_manifest_no_forbidden_permissions` | Merged manifests (debug + internal) carry zero `BIND_ACCESSIBILITY_SERVICE` / `SYSTEM_ALERT_WINDOW`; uses-permission set ⊆ {INTERNET, ACCESS_NETWORK_STATE, USE_BIOMETRIC, POST_NOTIFICATIONS} |
| S01-T2 | `test_S01_T2_dependency_audit_no_analytics_or_telemetry` | `:app:dependencies` on `internalRuntimeClasspath` + `debugRuntimeClasspath` resolves no analytics/telemetry/crash-reporter/ad SDK; every coordinate is on the frozen allowlist |
| S01-T3 | `test_S01_T3_internal_build_backup_and_debuggable_off` | Internal APK manifest: `android:allowBackup="false"` present; `android:debuggable` absent-or-false |
| S01-T4 | `test_S01_T4_tests_directory_immutable_guard` | `scripts/check-tests-immutable.sh --staged` rejects staged `tests/` edits (non-zero, stderr names it), honours `ALLOW_OWNER_TEST_EDIT=1`, and passes for non-`tests/` changes |
| S01-T5 | `test_S01_T5_independent_qa_runner_execution` | `scripts/run_qa_suite.sh` exists+executable, `--list-cases` matches the approved list, `--plan --report <file>` exits 0 with all 14 IDs when APK+gateway+device are ready, and `ci/tool-binding.txt` binds `build_tool=agy` ≠ `qa_tool=opencode-worker` |
| S02-T1 | `test_S02_T1_cold_start_shows_auth_prompt_before_unlock` | Cold start ⇒ auth UI within 10 s, zero chat/panel/preview content before unlock |
| S02-T2 | `test_S02_T2_cancel_prompt_stays_locked_retry_available_no_bypass` | BACK/cancel keeps app locked; `horizon_auth_retry` re-prompts within 5 s; no clickable skip/bypass node |
| S02-T3 | `test_S02_T3_seam_success_unlocks_to_destination` | Seam success ⇒ `horizon_unlocked` within 5 s, `horizon_locked` gone |
| S02-T4 | `test_S02_T4_pin_only_device_falls_back_and_unlocks` | PIN-only AVD falls back to the platform credential prompt; PIN `1234` + ENTER unlocks within 8 s |
| S02-T5 | `test_S02_T5_home_then_resume_requires_fresh_auth` | HOME → relaunch ⇒ locked again, zero content (re-auth on resume) |
| S02-T6 | `test_S02_T6_process_kill_never_restores_unlocked_state` | force-stop after unlock ⇒ relaunch is locked, state never persists |
| S02-T7 | `test_S02_T7_recents_thumbnail_secured_by_flag_secure` | Unlocked-screen screencap mean luminance < 10 (FLAG_SECURE blocks capture ⇒ recents thumbnail blank); task present in `dumpsys activity recents` |
| S33-T1 | `test_S33_T1_dusk_tokens_complete_and_exact` | `:core:design:dumpTokens` JSON contains every frozen Dusk role with exact values |
| S33-T2 | `test_S33_T2_theme_hardcode_gate_script_wired` | `scripts/check-theme-tokens.sh` exists+executable; `--check` and `--self-test` both exit 0 |

## Prerequisites (hard-fail, never skip)

A missing prerequisite is a **hard FAIL** whose message names what is missing
and the command that would provide it. Nothing in this suite skips or xfails —
a skipped case counts as NOT passed.

1. **Python env**: repo `.venv` with `pytest` (9.x) and Pillow
   (`.venv/bin/pip install -r tests/requirements-dev.txt` — orchestrator duty).
2. **Android SDK**: `adb` at `$ANDROID_HOME/platform-tools/adb` (falls back to
   `PATH`); `aapt2` under `$ANDROID_HOME/build-tools/*/aapt2` (S01-T1/T3).
3. **Gradle project**: `android/gradlew` (S01-T2, S33-T1); long gradle calls
   are capped at 300 s.
4. **APKs built** (S01-T1/T3/T5):
   `(cd android && ./gradlew :app:assembleDebug :app:assembleInternal)` —
   internal output lands in `android/app/build/outputs/apk/internal/*.apk`,
   debug output in `.../apk/debug/app-debug.apk`. The QA target variant is
   `internal` (installable, debug-keystore signed, `debuggable=false`).
5. **App installed on the emulators** (S02): the suite does not install for
   you; e.g. `adb -s emulator-5554 install -r -t android/app/build/outputs/apk/internal/*.apk`.
6. **Emulators started manually** by the orchestrator — the suite NEVER boots
   them:
   - `horizon_phone_api35` (primary; serial `emu-5554`/`emulator-5554` typical)
     — required by all S02 tests except T4. Identified as the FIRST online
     device in `adb devices`.
   - `horizon_pin_only_35` (PIN-only, second serial, typically `emulator-5556`)
     — required by S02-T4 only. Identified as the online device whose
     `ro.product.device` differs from the phone's, else the first distinct
     serial. If only one device is attached, S02-T4 fails with a clear message.
7. **Mac gateway stub** (S01-T5): `gateway/` with FastAPI app
   `horizon_gateway.main:app` on HTTPS `127.0.0.1:8643`, self-signed dev cert
   at `gateway/certs/dev-cert.pem` + `gateway/certs/dev-key.pem`, endpoint
   `/healthz`. The session fixture reuses an already-healthy gateway or spawns
   `uvicorn` from `.venv` (deps: `fastapi`, `uvicorn`) and tears down only
   what it spawned. Loopback only — no internet, no secrets.
8. **Build-tool scripts**: `scripts/check-tests-immutable.sh` (S01-T4),
   `scripts/run_qa_suite.sh` (S01-T5), `scripts/check-theme-tokens.sh`
   (S33-T2), and the Gradle task `:core:design:dumpTokens` (S33-T1) are
   implemented by the build tool; their absence fails the owning case by name.

## Running the suite

From the repo root (emulators already running, environment prepared above):

```bash
.venv/bin/python -m pytest tests/contract -q
```

Or a single case: `.venv/bin/python -m pytest tests/contract/test_s02_auth.py::test_S02_T3_seam_success_unlocks_to_destination -q`

Expected state today: **every case red** (no implementation yet). That is the
correct Stage 3 red state; the suite goes green only when the build lands.

Determinism notes: fixed waits where the contract dictates them (e.g. 2 s
after BACK, 3 s after relaunch); state-waiting uses bounded poll loops
(max 10 s, 0.5 s cadence); uiautomator dumps retry twice on races; S01-T4
clones to a temp dir and gate self-tests use temp fixtures — the real repo
tree is never mutated by the suite.

## AVD prep (orchestrator, manual)

```bash
# terminal 1 & 2:
$ANDROID_HOME/emulator/emulator -avd horizon_phone_api35 &
$ANDROID_HOME/emulator/emulator -avd horizon_pin_only_35 &
adb devices   # both serials must show state "device"
```

Boot order does not matter, but the **phone AVD must be the first device**
listed by `adb devices` (the `phone` fixture takes index 0); start it first if
both come up simultaneously. AVDs can be created via `scripts/create_avds.sh`.
No fingerprint enrollment is performed by anyone — see T1 interpretation.

## Seam contract (internal/debug builds only)

The AUTH test seam substitutes for BiometricPrompt callbacks that cannot be
driven headlessly. Real prompt behaviour is covered by S02-T1/T2; the seam
covers the *app's* reaction to auth outcomes (S02-T3/T5/T6/T7 setup).

- Receiver: manifest-declared, action `com.horizon.app.seam.AUTH`,
  string extra `result` ∈ {`success`, `cancel`, `deny`}.
- Invocation: `adb shell am broadcast -a com.horizon.app.seam.AUTH --es result success`
- Lifecycle: exported in `internal`/`debug` variants only; **inert in
  release** builds. The suite asserts the broadcast is acknowledged
  (`Broadcast completed`) and fails loudly when the receiver is absent.

## Content-desc contract

The app must expose exactly these accessibility markers (checked via
uiautomator dumps; substring match, case-insensitive):

- `horizon_locked` — lock/auth-gate screen visible.
- `horizon_unlocked` — authenticated destination visible.
- `horizon_auth_retry` — retry affordance on the lock screen (tap target).

While locked, NO node may match `/chat|thread|message|conversation|panel|
preview|history/i` in content-desc/resource-id/text, no `horizon_unlocked`
marker, and no clickable node matching `/skip|bypass|enter.?without|
continue.?anyway/i` in content-desc/resource-id.

## Interpretation notes (frozen)

**S02-T1/T2 — prompt-present, not fingerprint-present.** The harness cannot
enroll OS fingerprints headlessly (`adb emu fingerpress` timing is unreliable
and enrollment is interactive). With no fingerprint enrolled, the platform
shows the DEVICE_CREDENTIAL fallback *of the same BiometricPrompt*; that
satisfies "prompt appears immediately". The assertion is therefore:
auth-UI-present (app lock screen `horizon_locked` OR SystemUI credential
window with EditText/PIN/password markers or /unlock|fingerprint|PIN|pattern|
password/i text) **+ zero content nodes**. T2 additionally dismisses any
system prompt with KEYCODE_BACK (4) and requires the app's own lock screen
with retry afterwards.

**S02-T7 — black capture IS the pass condition.** `FLAG_SECURE` makes the
secure window's surface unavailable to every capture/snapshot consumer, so
`adb exec-out screencap -p` of the unlocked (but secure) app returns a
near-black frame (mean luminance < 10 asserted via Pillow). The system recents
thumbnail is generated from that same secured surface and is therefore blank —
no content assertion can be made *from* the black capture itself. The test
additionally verifies it snapshotted the right task via
`dumpsys activity recents` mentioning `com.horizon.app`, and that the post-
recents screencap still decodes.

**S02-T4 — second-device identification.** Both custom AVDs may report the
same `ro.product.device`; the fixture then falls back to distinct serials
(first non-phone device wins). Failure when only one device is attached names
`horizon_pin_only_35` explicitly. PIN setup uses best-effort `adb root`,
`locksettings clear` (errors ignored) and `locksettings set-pin 1234`.

**S33-T1 — value tolerance.** Hex comparisons are case-insensitive and accept
`#RRGGBB`/`#AARRGGBB` (with or without `0x`); container roles accept
`rgba(r,g,b,a)` strings (alpha compared ±0.01) or equivalent 8-bit hex;
radii accept bare numbers or `dp`-suffixed numbers; `radius_button` must be
the literal string `pill`. Role keys are the exact snake_case names pinned by
the build prompt. Unknown extra roles produce a WARNING, never a failure.

## Immutability rules for this directory

- No test uses `pytest.skip`/`xfail` — missing prerequisites fail hard.
- Every test name starts with its case token (`test_S01_T1_...`) and each of
  the 14 IDs has exactly one function; the approved list is authoritative.
- Changes go through the owner only: set `ALLOW_OWNER_TEST_EDIT=1` when
  committing harness edits (see S01-T4 for the enforced behaviour).
- The suite must stay hermetic: no internet, no emulator booting, no secrets,
  no mutation of the real tree (temp clones/fixtures only).
