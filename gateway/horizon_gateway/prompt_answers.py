"""Validate prompt answers against the committed surface schema."""

from __future__ import annotations

import re

ANSWER_KINDS = {
    "form": "form",
    "single_select": "choice",
    "multi_select": "choice",
    "clarification": "choice",
    "suggestions": "suggestion",
    "approval": "decision",
}


def form_answer(props: dict, fields: object) -> tuple[dict, list[str], dict]:
    if not isinstance(fields, dict):
        return {}, [], {"fields": "Expected an object"}
    schema = {field["id"]: field for field in props["fields"]}
    errors = {field: "Unknown field" for field in fields.keys() - schema.keys()}
    display = []
    for field, spec in schema.items():
        value = fields.get(field)
        if field not in fields:
            if spec.get("required"):
                errors[field] = "Required"
            continue
        if not isinstance(value, str):
            errors[field] = "Expected text"
        elif not value.strip():
            if spec.get("required"):
                errors[field] = "Required"
        elif spec.get("type") == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            errors[field] = "Expected an email address"
        else:
            display.append(value)
    return {"fields": fields}, display, errors


def choice_answer(kind: str, props: dict, answer: dict) -> tuple[dict, list[str], dict]:
    options = {option["id"]: option["label"] for option in props["options"]}
    selected = answer.get("optionIds", [])
    other = answer.get("otherText")
    errors = {}
    if not isinstance(selected, list) or any(
        not isinstance(item, str) or item not in options for item in selected
    ):
        bad = [
            str(item) for item in selected
            if not isinstance(item, str) or item not in options
        ] if isinstance(selected, list) else []
        errors["optionIds"] = (
            f"Unknown option IDs: {', '.join(bad)}" if bad else "Expected known option IDs"
        )
    elif len(selected) != len(set(selected)):
        errors["optionIds"] = "Duplicate options"
    if other is not None and (not isinstance(other, str) or not other.strip()):
        errors["otherText"] = "Expected nonempty text"
    if errors:
        return {}, [], errors
    if not selected and other is None:
        return {}, [], {"optionIds": "Select an option or enter Other"}
    if kind != "multi_select" and len(selected) + (other is not None) != 1:
        return {}, [], {"optionIds": "Select exactly one option or enter Other"}
    display = [options[item] for item in selected]
    if other is not None:
        display.append(other)
    return {"optionIds": selected, "otherText": other}, display, {}


def suggestion_answer(props: dict, answer: dict) -> tuple[dict, list[str], dict]:
    suggestions = {item["id"]: item["label"] for item in props["suggestions"]}
    selected = answer.get("suggestionId")
    other = answer.get("otherText")
    if isinstance(selected, str) and selected in suggestions and other is None:
        return {"suggestionId": selected}, [suggestions[selected]], {}
    if selected is None and isinstance(other, str) and other.strip():
        return {"otherText": other}, [other], {}
    return {}, [], {"suggestionId": "Select one known suggestion or enter Other"}


def validate_answer(kind: str, props: dict, answer: object) -> tuple[dict, str, dict]:
    expected = ANSWER_KINDS[kind]
    if not isinstance(answer, dict) or answer.get("kind") != expected:
        return {}, "", {"kind": f"Expected {expected}"}
    allowed = {
        "form": {"fields"}, "choice": {"optionIds", "otherText"},
        "suggestion": {"suggestionId", "otherText"}, "decision": {"decision"},
    }
    extras = answer.keys() - allowed[expected] - {"kind"}
    if extras:
        return {}, "", {field: "Unknown field" for field in extras}
    if expected == "form":
        canonical, display, errors = form_answer(props, answer.get("fields"))
    elif expected == "choice":
        canonical, display, errors = choice_answer(kind, props, answer)
    elif expected == "suggestion":
        canonical, display, errors = suggestion_answer(props, answer)
    else:
        decision = answer.get("decision")
        if decision not in ("approve", "deny"):
            return {}, "", {"decision": "Expected approve or deny"}
        canonical, display, errors = {"decision": decision}, [decision.title()], {}
    return {"kind": expected, **canonical}, ", ".join(display), errors


def supports_prompt(kind: str, props: object) -> bool:
    if kind not in ANSWER_KINDS or not isinstance(props, dict):
        return False
    key = {
        "form": "fields", "suggestion": "suggestions", "choice": "options",
    }.get(ANSWER_KINDS[kind])
    if key is None:
        return True
    records = props.get(key)
    return isinstance(records, list) and all(
        isinstance(item, dict) and isinstance(item.get("id"), str)
        and isinstance(item.get("label"), str) for item in records
    )
