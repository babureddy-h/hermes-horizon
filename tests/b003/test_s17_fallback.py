"""S17 — unknown/malformed surface fallback to own text + playground parity."""

from __future__ import annotations

import json

from helpers.b003_fixtures import (
    fixture,
    plain_text_surface,
    single_select_surface,
    surface_commit,
    text_delta,
    turn,
    turn_complete,
    unknown_surface,
)
from helpers.b003_ui import (
    SEAM_PLAYGROUND,
    app_alive,
    broadcast_seam,
    find_desc,
    has_desc,
    texts_joined,
)

UNKNOWN_FALLBACK = "Safe summary text for the widget"
MALFORMED_FALLBACK = "Malformed form fallback text"
OPTIONS_S1 = [{"id": "a", "label": "Alpha"}, {"id": "b", "label": "Beta"}]


def _norm(text: str) -> str:
    return " ".join(text.split())


def _inside_nodes(nodes, root_bounds):
    x1, y1, x2, y2 = root_bounds
    return [
        n for n in nodes
        if x1 <= n.center[0] <= x2 and y1 <= n.center[1] <= y2
    ]


def _assert_no_fixed_note(nodes, label: str) -> None:
    blob = (texts_joined(nodes) + " " + " ".join(n.desc for n in nodes)).lower()
    assert "can't display yet" not in blob, (
        f"{label}: old fixed note \"can't display yet\" still shown"
    )
    assert "cannot display" not in blob, (
        f"{label}: old fixed note \"cannot display\" still shown"
    )


def _fallback_inside(nodes, sid: str):
    root = find_desc(nodes, f"horizon_fallback_{sid}")[0]
    return root, _inside_nodes(nodes, root.bounds)


def _assert_no_controls(inside, label: str) -> None:
    interactive = [
        n for n in inside
        if n.clickable
        or "edittext" in n.cls.lower()
        or n.desc.endswith("_field")
        or "horizon_surface_" in n.desc
    ]
    assert not interactive, (
        f"{label}: interactive/editable control inside fallback: {interactive!r}"
    )


def _broadcast_playground(app, surface_dict: dict) -> None:
    broadcast_seam(
        app.device,
        SEAM_PLAYGROUND,
        {"payload": json.dumps(surface_dict)},
        timeout=30,
    )


def _playground_gateway(gateway_factory):
    return gateway_factory(
        fixture(
            conversations=[{"conversationId": "conv-1", "title": "Main"}],
            turns=[],
        )
    )


def _malformed_surface() -> dict:
    return {
        "surfaceId": "s1",
        "revision": 1,
        "componentType": "form",
        "props": {"title": "Broken form", "fields": "not-a-list"},
        "fallbackText": MALFORMED_FALLBACK,
        "promptId": None,
    }


def _unknown_surface_s1() -> dict:
    return unknown_surface(
        "s1",
        component_type="HoloWidget3D",
        props={"foo": "bar"},
        fallback_text=UNKNOWN_FALLBACK,
    )


def _unknown_fixture():
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "unknown_widget",
                [
                    text_delta("Unknown arriving "),
                    surface_commit("s1", _unknown_surface_s1(), 1),
                    text_delta(" tail text"),
                    turn_complete(),
                ],
                "turn-unknown",
                message_id="msg-unknown",
            ),
            turn(
                "plain_ok",
                [
                    surface_commit(
                        "s2",
                        plain_text_surface("s2", text="Plain valid body"),
                        1,
                    ),
                    turn_complete(),
                ],
                "turn-plain",
                message_id="msg-plain",
            ),
        ],
    )


def test_S17_T1_unknown_component_fallback_own_text(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_unknown_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("unknown_widget")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_fallback_s1")
            and "tail text" in texts_joined(ns),
            timeout=15.0,
            description="unknown surface fallback + follow-on text",
        )
        root, inside = _fallback_inside(nodes, "s1")
        assert UNKNOWN_FALLBACK in texts_joined(nodes), (
            f"S17-T1: own fallbackText missing: {texts_joined(nodes)!r}"
        )
        assert UNKNOWN_FALLBACK in texts_joined(inside), (
            f"S17-T1: own fallbackText missing inside container: "
            f"{texts_joined(inside)!r}"
        )
        for state in ("open", "settled", "submitting", "expired"):
            assert not has_desc(nodes, f"horizon_surface_s1 {state}"), (
                f"S17-T1: surface tag horizon_surface_s1 {state} present"
            )
        assert not find_desc(nodes, "horizon_surface_s1"), (
            f"S17-T1: horizon_surface_s1 tag present: "
            f"{find_desc(nodes, 'horizon_surface_s1')!r}"
        )
        _assert_no_controls(inside, "S17-T1")
        _assert_no_fixed_note(nodes, "S17-T1")
        assert app_alive(app.device), "S17-T1: app process not alive"
        assert has_desc(nodes, "horizon_chat_screen"), (
            "S17-T1: chat screen missing"
        )
        assert "tail text" in texts_joined(nodes), (
            f"S17-T1: follow-on text missing: {texts_joined(nodes)!r}"
        )

        app.send_composer("plain_ok")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s2 open")
            and "Plain valid body" in texts_joined(ns),
            timeout=15.0,
            description="follow-on plain surface renders",
        )
        assert has_desc(nodes, "horizon_surface_s2 open")
        assert "Plain valid body" in texts_joined(nodes)
    finally:
        gw.stop()


def test_S17_T1_playground_parity_unknown_component(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_unknown_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("unknown_widget")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_fallback_s1")
            and "tail text" in texts_joined(ns),
            timeout=15.0,
            description="production unknown fallback",
        )
        _root, inside = _fallback_inside(nodes, "s1")
        prod_text = _norm(texts_joined(inside))
        prod_desc = sorted({n.desc for n in inside if n.desc})
        _assert_no_controls(inside, "S17-T1 parity production")
        _assert_no_fixed_note(nodes, "S17-T1 parity production")
        assert "horizon_fallback_s1" in prod_desc, prod_desc
        assert not any(
            "horizon_surface_s1" in d for d in prod_desc
        ), prod_desc

        app.relaunch_unlocked()
        _broadcast_playground(app, _unknown_surface_s1())
        pg_nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_playground_screen")
            and has_desc(ns, "horizon_fallback_s1"),
            timeout=15.0,
            description="playground unknown fallback",
        )
        assert has_desc(pg_nodes, "horizon_playground_screen")
        pg_root, pg_inside = _fallback_inside(pg_nodes, "s1")
        pg_text = _norm(texts_joined(pg_inside))
        pg_desc = sorted({n.desc for n in pg_inside if n.desc})
        _assert_no_controls(pg_inside, "S17-T1 parity playground")
        _assert_no_fixed_note(pg_nodes, "S17-T1 parity playground")
        assert "horizon_fallback_s1" in pg_desc, pg_desc
        assert not any(
            "horizon_surface_s1" in d for d in pg_desc
        ), pg_desc
        assert prod_text == pg_text, (
            f"S17-T1 parity: production text {prod_text!r} != "
            f"playground text {pg_text!r}"
        )
        assert prod_text == _norm(UNKNOWN_FALLBACK), (
            f"S17-T1 parity: expected own fallbackText "
            f"{_norm(UNKNOWN_FALLBACK)!r}, got {prod_text!r}"
        )
        assert pg_text == _norm(UNKNOWN_FALLBACK), pg_text
        assert pg_root.text.strip() or texts_joined(pg_inside).strip()
    finally:
        gw.stop()


def _malformed_fixture():
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "malformed_form",
                [
                    text_delta("Malformed "),
                    surface_commit("s1", _malformed_surface(), 1),
                    text_delta(" after"),
                    turn_complete(),
                ],
                "turn-malformed",
                message_id="msg-malformed",
            )
        ],
    )


def test_S17_T2_malformed_known_component_fallback_own_text(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_malformed_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("malformed_form")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_fallback_s1")
            and "after" in texts_joined(ns),
            timeout=15.0,
            description="malformed form fallback + follow-on text",
        )
        _root, inside = _fallback_inside(nodes, "s1")
        assert MALFORMED_FALLBACK in texts_joined(nodes), (
            f"S17-T2: own fallbackText missing: {texts_joined(nodes)!r}"
        )
        assert MALFORMED_FALLBACK in texts_joined(inside), (
            f"S17-T2: own fallbackText missing inside container: "
            f"{texts_joined(inside)!r}"
        )
        assert not find_desc(nodes, "horizon_form_s1_"), (
            f"S17-T2: form controls rendered for malformed surface: "
            f"{find_desc(nodes, 'horizon_form_s1_')!r}"
        )
        assert not find_desc(nodes, "horizon_surface_s1"), (
            f"S17-T2: horizon_surface_s1 tag present: "
            f"{find_desc(nodes, 'horizon_surface_s1')!r}"
        )
        _assert_no_controls(inside, "S17-T2")
        _assert_no_fixed_note(nodes, "S17-T2")
        assert app_alive(app.device), "S17-T2: app process not alive"
        joined = texts_joined(nodes)
        assert "Malformed" in joined and "after" in joined, (
            f"S17-T2: follow-on text missing: {joined!r}"
        )
    finally:
        gw.stop()


def test_S17_T2_playground_parity_malformed_known_component(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_malformed_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("malformed_form")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_fallback_s1")
            and "after" in texts_joined(ns),
            timeout=15.0,
            description="production malformed fallback",
        )
        _root, inside = _fallback_inside(nodes, "s1")
        prod_text = _norm(texts_joined(inside))
        _assert_no_controls(inside, "S17-T2 parity production")
        _assert_no_fixed_note(nodes, "S17-T2 parity production")
        assert not find_desc(nodes, "horizon_form_s1_")

        app.relaunch_unlocked()
        _broadcast_playground(app, _malformed_surface())
        pg_nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_playground_screen")
            and has_desc(ns, "horizon_fallback_s1"),
            timeout=15.0,
            description="playground malformed fallback",
        )
        assert has_desc(pg_nodes, "horizon_playground_screen")
        _pg_root, pg_inside = _fallback_inside(pg_nodes, "s1")
        pg_text = _norm(texts_joined(pg_inside))
        _assert_no_controls(pg_inside, "S17-T2 parity playground")
        _assert_no_fixed_note(pg_nodes, "S17-T2 parity playground")
        assert not find_desc(pg_nodes, "horizon_form_s1_"), (
            "S17-T2 parity: form controls rendered in playground fallback"
        )
        assert prod_text == pg_text, (
            f"S17-T2 parity: production text {prod_text!r} != "
            f"playground text {pg_text!r}"
        )
        assert _norm(MALFORMED_FALLBACK) in prod_text, (
            f"S17-T2 parity: expected own fallbackText, got {prod_text!r}"
        )
    finally:
        gw.stop()


def _mixed_fixture():
    return fixture(
        conversations=[{"conversationId": "conv-1", "title": "Main"}],
        turns=[
            turn(
                "mixed_turn",
                [
                    surface_commit(
                        "s1",
                        single_select_surface("s1", OPTIONS_S1, prompt_id="p1"),
                        1,
                    ),
                    surface_commit(
                        "s2",
                        unknown_surface(
                            "s2",
                            component_type="HoloWidget3D",
                            fallback_text="Unknown second widget",
                        ),
                        1,
                    ),
                    turn_complete(),
                ],
                "turn-mixed",
                message_id="msg-mixed",
            )
        ],
        prompts={"p1": {"kind": "single_select", "revision": 1}},
    )


def test_S17_T3_mixed_valid_and_unknown_same_turn(
    app, gateway_factory
) -> None:
    gw = gateway_factory(_mixed_fixture())
    try:
        app.boot_paired(gw)
        app.send_composer("mixed_turn")
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_surface_s1 open")
            and has_desc(ns, "horizon_fallback_s2"),
            timeout=15.0,
            description="mixed valid s1 + fallback s2",
        )
        for tag in (
            "horizon_choice_s1_option_a",
            "horizon_choice_s1_option_b",
            "horizon_choice_s1_option_other",
            "horizon_choice_s1_send",
        ):
            found = find_desc(nodes, tag)
            assert found, f"S17-T3: missing control {tag}"
            assert found[0].clickable is True, (
                f"S17-T3: control {tag} not clickable: {found[0]!r}"
            )
        _root, inside = _fallback_inside(nodes, "s2")
        assert "Unknown second widget" in texts_joined(inside), (
            f"S17-T3: fallback text missing: {texts_joined(inside)!r}"
        )
        _assert_no_controls(inside, "S17-T3")
        _assert_no_fixed_note(nodes, "S17-T3")
        assert has_desc(nodes, "horizon_fallback_s2")
        assert not find_desc(nodes, "horizon_surface_s2"), (
            f"S17-T3: horizon_surface_s2 present: "
            f"{find_desc(nodes, 'horizon_surface_s2')!r}"
        )

        app.tap_desc("horizon_choice_s1_option_a")
        nodes = app.wait_nodes(
            lambda ns: bool(find_desc(ns, "horizon_choice_s1_option_a"))
            and find_desc(ns, "horizon_choice_s1_option_a")[0].selected,
            timeout=10.0,
            description="s1 option a selected",
        )
        composer = find_desc(nodes, "horizon_composer_field")
        assert composer, "S17-T3: composer missing after selection"
        assert composer[0].enabled is True, (
            f"S17-T3: composer disabled: {composer[0]!r}"
        )
        assert has_desc(nodes, "horizon_fallback_s2"), (
            "S17-T3: fallback s2 vanished after s1 interaction"
        )
        assert not find_desc(nodes, "horizon_surface_s2")
    finally:
        gw.stop()


def test_S17_T3_playground_parity_valid_and_unknown_ordering(
    app, gateway_factory
) -> None:
    gw = _playground_gateway(gateway_factory)
    try:
        app.boot_paired(gw)
        app.relaunch_unlocked()
        valid = single_select_surface("s1", OPTIONS_S1, prompt_id="p1")
        _broadcast_playground(app, valid)
        nodes = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_playground_screen")
            and has_desc(ns, "horizon_surface_s1 open"),
            timeout=15.0,
            description="playground valid single_select",
        )
        assert has_desc(nodes, "horizon_playground_screen")
        for tag in (
            "horizon_choice_s1_option_a",
            "horizon_choice_s1_option_b",
            "horizon_choice_s1_option_other",
            "horizon_choice_s1_send",
        ):
            found = find_desc(nodes, tag)
            assert found, f"S17-T3 playground: missing control {tag}"
            assert found[0].clickable is True, (
                f"S17-T3 playground: control {tag} not clickable"
            )
        assert not has_desc(nodes, "horizon_fallback_s1"), (
            "S17-T3 playground: valid single_select rendered as fallback"
        )

        unknown = unknown_surface(
            "s2",
            component_type="HoloWidget3D",
            props={"foo": "bar"},
            fallback_text="Unknown playground widget",
        )
        _broadcast_playground(app, unknown)
        nodes2 = app.wait_nodes(
            lambda ns: has_desc(ns, "horizon_playground_screen")
            and has_desc(ns, "horizon_fallback_s2"),
            timeout=15.0,
            description="playground unknown fallback",
        )
        assert has_desc(nodes2, "horizon_playground_screen")
        assert not find_desc(nodes2, "horizon_surface_s2"), (
            "S17-T3 playground: unknown payload rendered as surface"
        )
        _root, inside = _fallback_inside(nodes2, "s2")
        assert "Unknown playground widget" in texts_joined(nodes2), (
            "S17-T3 playground: own fallbackText missing"
        )
        assert "Unknown playground widget" in texts_joined(inside)
        _assert_no_controls(inside, "S17-T3 playground")
        _assert_no_fixed_note(nodes2, "S17-T3 playground")
    finally:
        gw.stop()
