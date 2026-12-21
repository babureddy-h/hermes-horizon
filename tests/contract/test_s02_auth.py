"""S02 (Epic 0) — auth gate: frozen Sprint 1 contract cases (runtime, adb-driven).

Case IDs and behaviours are IMMUTABLE (Stage 3 contract, batch B001). Each
test maps 1:1 to a line in ``tests/approved/sprint1-b001.txt``. No skips, no
xfails: every missing prerequisite (device, APK, seam receiver) is a hard
failure naming what is missing. The suite never boots emulators — both AVDs
are started manually by the orchestrator.

Frozen contracts referenced throughout:

* content-desc markers: ``horizon_locked``, ``horizon_unlocked``,
  ``horizon_auth_retry``.
* AUTH seam (internal/debug builds only, inert in release): manifest-declared
  receiver, action ``com.horizon.app.seam.AUTH``, string extra ``result`` in
  {success, cancel, deny}.
"""

from __future__ import annotations

import time

import pytest

from helpers.adb_utils import (
    KEYCODE_BACK,
    KEYCODE_ENTER,
    KEYCODE_HOME,
    KEYCODE_RECENTS,
    LOCKED_DESC,
    RETRY_DESC,
    UNLOCKED_DESC,
    Device,
    HarnessError,
    app_lock_screen_visible,
    auth_prompt_present,
    bypass_nodes,
    content_nodes,
    is_system_credential_prompt,
    mean_luminance,
    parse_dump_xml,
    unlocked_visible,
)

#: Fixed waits dictated by the frozen encodings.
WAIT_AFTER_BACK_S = 2.0        # T2: settle after dismissing the prompt with BACK
WAIT_AFTER_HOME_S = 2.0        # T5: settle after pressing HOME
WAIT_AFTER_RELAUNCH_S = 3.0    # T5/T6: settle after cold start / relaunch
WAIT_AFTER_HOME_T7_S = 1.0     # T7: settle after HOME before opening recents
WAIT_BEFORE_RECENTS_T7_S = 1.5  # T7: settle for the recents overview
PIN_DIGITS = "1234"


def _unlock_via_seam(device: Device, *, timeout: float = 5.0) -> None:
    """Fire the AUTH seam with result=success and wait for the unlocked marker.

    Shared plumbing for T3/T5/T6/T7 (not a collected test — no ``test_`` prefix).
    Raises HarnessError on broadcast failure or when the app does not transition
    within ``timeout`` seconds.
    """
    device.broadcast_seam_auth("success")
    deadline = time.monotonic() + timeout
    last_text = ""
    while time.monotonic() < deadline:
        try:
            last_text = device.dump_xml()
        except HarnessError as exc:
            last_text = f"<dump failed: {exc}>"
            time.sleep(0.5)
            continue
        if unlocked_visible(parse_dump_xml(last_text)):
            return
        time.sleep(0.5)
    raise HarnessError(
        f"app did not reach unlocked state ({UNLOCKED_DESC}) within {timeout:.0f}s "
        f"after seam success on {device.serial}; last dump head: {last_text[:800]}"
    )


def test_S02_T1_cold_start_shows_auth_prompt_before_unlock(fresh_app: Device) -> None:
    """S02-T1: cold start lands on an auth prompt with zero content behind it.

    Verbatim contract: "Cold start app on biometric-enrolled emulator ->
    ``BiometricPrompt`` appears immediately; zero chat/panel/preview pixels
    rendered prior to unlock."

    Encoding: force-stop (done by ``fresh_app``); ``adb shell am start -W -n
    com.horizon.app/.MainActivity``; within 10 s capture a uiautomator dump;
    assert an auth UI is present — either the app lock screen (content-desc
    contains ``horizon_locked``) OR a system credential/biometric prompt
    window (package ``com.android.systemui`` with an EditText/password field,
    or biometric dialog texts matching /unlock|fingerprint|PIN|pattern|
    password/i).

    Interpretation (documented per contract): the suite cannot enroll OS
    fingerprints headlessly, so with no fingerprint enrolled the platform shows
    the DEVICE_CREDENTIAL fallback of the SAME BiometricPrompt — that still
    satisfies "prompt appears immediately". The assertion is therefore
    prompt-present + zero-content. Zero-content: no node whose
    content-desc/resource-id/text matches /chat|thread|message|conversation|
    panel|preview|history/i, and no node with content-desc ``horizon_unlocked``.
    """
    last_text = ""
    nodes = []
    saw_prompt = False
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            last_text = fresh_app.dump_xml()
        except HarnessError as exc:
            last_text = f"<dump failed: {exc}>"
            time.sleep(0.5)
            continue
        nodes = parse_dump_xml(last_text)
        if auth_prompt_present(nodes):
            saw_prompt = True
            break
        time.sleep(0.5)

    assert saw_prompt, (
        "S02-T1: no auth UI (lock screen or system credential prompt) appeared "
        f"within 10s of cold start on {fresh_app.serial}; last dump head: "
        f"{last_text[:1200]}"
    )

    leaks = content_nodes(nodes)
    assert not leaks, (
        "S02-T1: content leaked before unlock — nodes matching "
        "/chat|thread|message|conversation|panel|preview|history/i: "
        f"{[(n.content_desc, n.resource_id, n.text) for n in leaks][:5]}"
    )
    assert not unlocked_visible(nodes), (
        f"S02-T1: {UNLOCKED_DESC} visible before any authentication"
    )


def test_S02_T2_cancel_prompt_stays_locked_retry_available_no_bypass(
    fresh_app: Device,
) -> None:
    """S02-T2: cancelling the prompt keeps the app locked, with retry, no bypass.

    Verbatim contract: "Cancel or fail ``BiometricPrompt`` -> app stays locked;
    retry prompt available, no bypass path exists."

    Encoding: cold start (``fresh_app``); dismiss any system prompt with
    KEYCODE_BACK (4); wait 2 s; dump => assert locked state (content-desc
    ``horizon_locked`` present, no ``horizon_unlocked``, no content nodes).
    Retry: tap the app's retry affordance (content-desc ``horizon_auth_retry``)
    via ``adb shell input tap`` at its bounds centre => within 5 s auth UI
    present again (lock screen or system prompt). Bypass scan: dump must
    contain no clickable node with content-desc/resource-id matching
    /skip|bypass|enter.?without|continue.?anyway/i.
    """
    try:
        fresh_app.keyevent(KEYCODE_BACK)
        time.sleep(WAIT_AFTER_BACK_S)

        text = fresh_app.dump_xml()
        nodes = parse_dump_xml(text)
        assert app_lock_screen_visible(nodes), (
            "S02-T2: after dismissing the prompt with BACK, the app is not "
            f"locked (no {LOCKED_DESC} marker); dump head: {text[:1200]}"
        )
        assert not unlocked_visible(nodes), (
            f"S02-T2: {UNLOCKED_DESC} visible after cancel — bypass!"
        )
        leaks = content_nodes(nodes)
        assert not leaks, (
            f"S02-T2: content nodes visible while locked: "
            f"{[(n.content_desc, n.resource_id, n.text) for n in leaks][:5]}"
        )

        retry_nodes = [
            n for n in nodes if RETRY_DESC.lower() in n.content_desc.lower()
        ]
        assert retry_nodes, (
            "S02-T2: lock screen exposes no retry affordance "
            f"(content-desc {RETRY_DESC!r}) — retry must be available"
        )
        cx, cy = retry_nodes[0].center
        fresh_app.shell(f"input tap {cx} {cy}", timeout=15)

        saw_prompt = False
        deadline = time.monotonic() + 5.0
        final_text = text
        while time.monotonic() < deadline:
            try:
                final_text = fresh_app.dump_xml()
            except HarnessError as exc:
                final_text = f"<dump failed: {exc}>"
                time.sleep(0.5)
                continue
            if auth_prompt_present(parse_dump_xml(final_text)):
                saw_prompt = True
                break
            time.sleep(0.5)
        assert saw_prompt, (
            "S02-T2: after tapping retry, no auth UI reappeared within 5s; "
            f"dump head: {final_text[:1200]}"
        )

        final_nodes = parse_dump_xml(final_text)
        bypasses = bypass_nodes(final_nodes)
        assert not bypasses, (
            "S02-T2: clickable bypass affordance present while locked "
            "(matching /skip|bypass|enter.?without|continue.?anyway/i): "
            f"{[(n.content_desc, n.resource_id) for n in bypasses][:5]}"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))


def test_S02_T3_seam_success_unlocks_to_destination(fresh_app: Device) -> None:
    """S02-T3: successful authentication transitions straight to unlocked UI.

    Verbatim contract: "Authenticate successfully on biometric device ->
    transitions directly into unlocked destination."

    Encoding: use the INTERNAL-BUILD test seam (manifest-declared receiver,
    action ``com.horizon.app.seam.AUTH``, extra ``result`` = success|cancel|
    deny; inert in release builds): ``adb shell am broadcast -a
    com.horizon.app.seam.AUTH --es result success``. Within 5 s dump =>
    content-desc ``horizon_unlocked`` present and ``horizon_locked`` absent.

    Interpretation (documented per contract): this seam substitutes for the
    BiometricPrompt SUCCESS callback, which cannot be driven headlessly; real
    prompt coverage lives in T1/T2. The seam exists only in internal/debug
    builds and is inert in release builds.
    """
    try:
        _unlock_via_seam(fresh_app, timeout=5.0)
        text = fresh_app.dump_xml()
        nodes = parse_dump_xml(text)
        assert unlocked_visible(nodes), (
            f"S02-T3: {UNLOCKED_DESC} not present after seam success; dump head: "
            f"{text[:1200]}"
        )
        assert not app_lock_screen_visible(nodes), (
            f"S02-T3: {LOCKED_DESC} still present after successful auth — the "
            "transition to the unlocked destination did not complete"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))


def test_S02_T4_pin_only_device_falls_back_and_unlocks(pin_device: Device) -> None:
    """S02-T4: PIN-only AVD falls back to the platform PIN prompt and unlocks.

    Verbatim contract: "Cold start app on no-biometrics, PIN-only emulator ->
    falls back to platform screen-lock PIN prompt and unlocks on valid PIN."

    Encoding: target the SECOND adb device (the ``horizon_pin_only_35`` AVD —
    the ``pin_device`` fixture identifies it by a differing ``ro.product.
    device`` prop or distinct serial, and fails clearly if only one device is
    attached). Setup: ``adb -s <pin> root`` (tolerate failure), then
    ``locksettings clear`` (errors ignored) + ``locksettings set-pin 1234``.
    Cold start on that device; within 10 s assert the system credential prompt
    is showing (package ``com.android.systemui`` + EditText/PIN/password
    node); type the PIN (``input text 1234``), press KEYCODE_ENTER (66);
    within 8 s assert ``horizon_unlocked`` appears on that device.
    """
    try:
        # Setup: root is best-effort (userdebug images accept it, tolerate refusal).
        pin_device.shell("root", timeout=30)
        time.sleep(2.0)  # give adbd a moment to restart after `adb root`
        clear = pin_device.shell("locksettings clear", timeout=30)  # errors ignored
        if clear.returncode != 0:
            # Idempotent credential reset (card t_3f014bc8): a leftover PIN from a
            # previous run blocks plain `clear` (rc=255, old-credential verification
            # required), which then makes `set-pin` fail rc=255 on every consecutive
            # verify run. Clearing the known prior-run PIN via `clear --old` restores
            # idempotency. Errors ignored here too; on a clean device plain `clear`
            # already returns 0, so this branch only runs when a credential blocks us.
            pin_device.shell(f"locksettings clear --old {PIN_DIGITS}", timeout=30)
            time.sleep(1.0)  # let the credential removal settle before re-setting
        proc = pin_device.shell(f"locksettings set-pin {PIN_DIGITS}", timeout=30)
        setup_out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        assert proc.returncode == 0 and "error" not in setup_out.lower(), (
            f"S02-T4: failed to set up the PIN on {pin_device.serial}: {setup_out}"
        )

        pin_device.wake()
        time.sleep(1.0)
        pin_device.launch()

        saw_prompt = False
        last_text = ""
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                last_text = pin_device.dump_xml()
            except HarnessError as exc:
                last_text = f"<dump failed: {exc}>"
                time.sleep(0.5)
                continue
            if is_system_credential_prompt(parse_dump_xml(last_text)):
                saw_prompt = True
                break
            time.sleep(0.5)
        assert saw_prompt, (
            "S02-T4: no system credential/PIN prompt appeared within 10s of "
            f"cold start on the PIN-only device {pin_device.serial}; dump head: "
            f"{last_text[:1200]}"
        )

        pin_device.input_text(PIN_DIGITS)
        time.sleep(0.5)
        pin_device.keyevent(KEYCODE_ENTER)

        unlocked = False
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            try:
                text = pin_device.dump_xml()
            except HarnessError:
                time.sleep(0.5)
                continue
            if unlocked_visible(parse_dump_xml(text)):
                unlocked = True
                break
            time.sleep(0.5)
        assert unlocked, (
            f"S02-T4: {UNLOCKED_DESC} never appeared on {pin_device.serial} "
            "within 8s after entering the PIN"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))


def test_S02_T5_home_then_resume_requires_fresh_auth(fresh_app: Device) -> None:
    """S02-T5: backgrounding and reopening demands fresh device auth.

    Verbatim contract: "Background app (Home button) and reopen -> requires
    fresh device auth before showing any unlocked screen."

    Encoding: phone device; seam success => unlocked; ``input keyevent 3``
    (HOME); wait 2 s; ``am start -W -n com.horizon.app/.MainActivity``; wait
    3 s; dump => ``horizon_locked`` present, ``horizon_unlocked`` ABSENT, zero
    content nodes. Lock-timeout policy: re-auth on resume.
    """
    try:
        _unlock_via_seam(fresh_app, timeout=5.0)

        fresh_app.keyevent(KEYCODE_HOME)
        time.sleep(WAIT_AFTER_HOME_S)
        fresh_app.launch()
        time.sleep(WAIT_AFTER_RELAUNCH_S)

        text = fresh_app.dump_xml()
        nodes = parse_dump_xml(text)
        assert app_lock_screen_visible(nodes), (
            f"S02-T5: app resumed without re-auth lock ({LOCKED_DESC} absent); "
            f"dump head: {text[:1200]}"
        )
        assert not unlocked_visible(nodes), (
            f"S02-T5: {UNLOCKED_DESC} survived background/resume — stale auth!"
        )
        leaks = content_nodes(nodes)
        assert not leaks, (
            f"S02-T5: content nodes visible right after resume without auth: "
            f"{[(n.content_desc, n.resource_id, n.text) for n in leaks][:5]}"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))


def test_S02_T6_process_kill_never_restores_unlocked_state(fresh_app: Device) -> None:
    """S02-T6: killing the process after unlock never restores unlocked state.

    Verbatim contract: "Kill process after unlock and relaunch -> never
    restores unlocked state without re-auth."

    Encoding: seam success => unlocked; ``am force-stop com.horizon.app``;
    cold start; wait 3 s; dump => locked present, unlocked absent, zero
    content nodes.
    """
    try:
        _unlock_via_seam(fresh_app, timeout=5.0)

        fresh_app.force_stop()
        fresh_app.launch()
        time.sleep(WAIT_AFTER_RELAUNCH_S)  # 3 s settle, per contract

        text = fresh_app.dump_xml()
        nodes = parse_dump_xml(text)
        assert app_lock_screen_visible(nodes), (
            f"S02-T6: relaunched app skipped the lock ({LOCKED_DESC} absent); "
            f"dump head: {text[:1200]}"
        )
        assert not unlocked_visible(nodes), (
            f"S02-T6: {UNLOCKED_DESC} restored after process kill — persisted "
            "auth state leak!"
        )
        leaks = content_nodes(nodes)
        assert not leaks, (
            f"S02-T6: content nodes visible after kill/relaunch without auth: "
            f"{[(n.content_desc, n.resource_id, n.text) for n in leaks][:5]}"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))


def test_S02_T7_recents_thumbnail_secured_by_flag_secure(fresh_app: Device) -> None:
    """S02-T7: recents snapshot of the backgrounded app is blank/secured.

    Verbatim contract: "Inspect OS recents snapshot while backgrounded ->
    blank/secured (``FLAG_SECURE``), zero chat content visible."

    Encoding: seam success => unlocked; assert ``horizon_unlocked`` present
    (content is on screen); screencap NOW (``adb exec-out screencap -p``) =>
    decode with Pillow => mean luminance < 10 (a near-black capture proves
    FLAG_SECURE blocks surface capture; the system recents thumbnail is
    generated from the same secured surface, hence blank). Then HOME
    (keyevent 3), wait 1 s, open recents (``input keyevent 187``), wait 1.5 s,
    screencap => decode OK; assert ``adb shell dumpsys activity recents``
    output mentions ``com.horizon.app`` (we snapshotted the right task).

    Interpretation (documented per contract): no content assertion can be
    made from the black capture itself — the near-black capture IS the pass
    condition, because FLAG_SECURE makes the surface unavailable to any
    capture/snapshot consumer, so the recents thumbnail renders blank.
    """
    try:
        _unlock_via_seam(fresh_app, timeout=5.0)

        first_png = fresh_app.screencap_png()
        lum = mean_luminance(first_png)
        assert lum < 10.0, (
            f"S02-T7: mean luminance of the unlocked-screen capture is "
            f"{lum:.2f} (>= 10) — FLAG_SECURE is not blocking surface capture"
        )

        fresh_app.keyevent(KEYCODE_HOME)
        time.sleep(WAIT_AFTER_HOME_T7_S)
        fresh_app.keyevent(KEYCODE_RECENTS)
        time.sleep(WAIT_BEFORE_RECENTS_T7_S)

        second_png = fresh_app.screencap_png()
        try:
            mean_luminance(second_png)  # decode OK is the assertion here
        except Exception as exc:  # undecodable payload => harness failure
            pytest.fail(
                f"S02-T7: recents screencap is not a decodable PNG: {exc}"
            )

        proc = fresh_app.shell("dumpsys activity recents", timeout=30)
        assert "com.horizon.app" in (proc.stdout or ""), (
            "S02-T7: dumpsys activity recents does not mention com.horizon.app "
            "— the wrong task was snapshotted"
        )
    except HarnessError as exc:
        pytest.fail(str(exc))