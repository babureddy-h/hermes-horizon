"""Deterministic fixture builders for Batch B003 / Feature F02 (S11-S18).

Every builder returns plain JSON-serialisable dicts matching the frozen
``HORIZON_AGENT_FIXTURE`` schema (section B of the frozen contract).
"""

from __future__ import annotations

from typing import Any, Optional, Sequence


# ---------------------------------------------------------------------------
# Event builders
# ---------------------------------------------------------------------------


def text_delta(text: str) -> dict:
    return {"type": "text_delta", "text": text}


def barrier(name: str) -> dict:
    return {"type": "barrier", "name": name}


def surface_begin(sid: str, rev: int = 1) -> dict:
    return {"type": "surface_begin", "surfaceId": sid, "revision": rev}


def surface_part(sid: str, part: str, rev: int = 1) -> dict:
    return {"type": "surface_part", "surfaceId": sid, "revision": rev, "part": part}


def surface_commit(sid: str, surface: dict, rev: int = 1) -> dict:
    return {
        "type": "surface_commit",
        "surfaceId": sid,
        "revision": rev,
        "surface": surface,
    }


def prompt_resolved(prompt_id: str, rev: int, settlement: dict) -> dict:
    return {
        "type": "prompt_resolved",
        "promptId": prompt_id,
        "revision": rev,
        "settlement": settlement,
    }


def secret_prompt(
    prompt_id: str,
    surface_id: str,
    title: str = "Enter secret",
    description: str = "Used once, never stored",
) -> dict:
    """Live-only secret challenge prompt event (never journaled)."""
    return {
        "type": "secret_prompt",
        "promptId": prompt_id,
        "surfaceId": surface_id,
        "title": title,
        "description": description,
    }


def turn_complete() -> dict:
    return {"type": "turn_complete"}


# ---------------------------------------------------------------------------
# Surface builders
# ---------------------------------------------------------------------------


def _surface(
    sid: str,
    component_type: str,
    props: dict,
    fallback_text: str,
    prompt_id: Optional[str],
    revision: int,
) -> dict:
    return {
        "surfaceId": sid,
        "revision": revision,
        "componentType": component_type,
        "props": props,
        "fallbackText": fallback_text,
        "promptId": prompt_id,
    }


def plain_text_surface(
    sid: str,
    text: str = "",
    fallback_text: Optional[str] = None,
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "plain_text",
        {"text": text},
        fallback_text if fallback_text is not None else text,
        None,
        revision,
    )


def form_surface(
    sid: str,
    fields: Sequence[dict],
    title: str = "Details",
    prompt_id: str = "p1",
    fallback_text: str = "Form fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "form",
        {"title": title, "fields": [dict(f) for f in fields]},
        fallback_text,
        prompt_id,
        revision,
    )


def single_select_surface(
    sid: str,
    options: Sequence[dict],
    title: str = "Choose one",
    prompt_id: str = "p1",
    fallback_text: str = "Choice fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "single_select",
        {"title": title, "options": [dict(o) for o in options]},
        fallback_text,
        prompt_id,
        revision,
    )


def multi_select_surface(
    sid: str,
    options: Sequence[dict],
    title: str = "Choose any",
    prompt_id: str = "p1",
    fallback_text: str = "Multi choice fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "multi_select",
        {"title": title, "options": [dict(o) for o in options]},
        fallback_text,
        prompt_id,
        revision,
    )


def suggestions_surface(
    sid: str,
    suggestions: Sequence[dict],
    title: str = "Suggested answers",
    prompt_id: str = "p1",
    fallback_text: str = "Suggestions fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "suggestions",
        {"title": title, "suggestions": [dict(s) for s in suggestions]},
        fallback_text,
        prompt_id,
        revision,
    )


def approval_surface(
    sid: str,
    prompt_id: str = "p1",
    title: str = "Approve action?",
    details: str = "",
    fallback_text: str = "Approval fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "approval",
        {"title": title, "details": details},
        fallback_text,
        prompt_id,
        revision,
    )


def clarification_surface(
    sid: str,
    options: Sequence[dict],
    title: str = "Clarify",
    prompt_id: str = "p1",
    fallback_text: str = "Clarification fallback text",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        "clarification",
        {"title": title, "options": [dict(o) for o in options]},
        fallback_text,
        prompt_id,
        revision,
    )


def unknown_surface(
    sid: str,
    component_type: str = "HoloWidget3D",
    props: Optional[dict] = None,
    fallback_text: str = "Safe summary text for the widget",
    revision: int = 1,
) -> dict:
    return _surface(
        sid,
        component_type,
        dict(props) if props is not None else {},
        fallback_text,
        None,
        revision,
    )


# ---------------------------------------------------------------------------
# Turn / whole-fixture builders
# ---------------------------------------------------------------------------


def turn(
    trigger_text: str,
    events: Sequence[dict],
    turn_id: str,
    message_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> dict:
    record: dict[str, Any] = {
        "triggerText": trigger_text,
        "turnId": turn_id,
        "messageId": message_id if message_id is not None else f"msg-{turn_id}",
        "events": [dict(e) for e in events],
    }
    if conversation_id is not None:
        record["conversationId"] = conversation_id
    return record


def fixture(
    conversations: Optional[Sequence[dict]] = None,
    turns: Optional[Sequence[dict]] = None,
    prompts: Optional[dict] = None,
) -> dict:
    convs = (
        [dict(c) for c in conversations]
        if conversations is not None
        else [{"conversationId": "conv-1", "title": "Main"}]
    )
    return {
        "version": 1,
        "conversations": convs,
        "turns": [dict(t) for t in (turns or [])],
        "prompts": dict(prompts or {}),
    }
