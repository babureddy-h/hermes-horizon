"""Fixture-backed conversation execution and replayable A2UI streams."""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from horizon_gateway.chat_store import ChatStore
from horizon_gateway.identity import IdentityStore, error
from horizon_gateway.prompt_answers import supports_prompt, validate_answer

router = APIRouter(prefix="/v1/conversations")
SECRET_CLOSE_REASONS = {"submitted", "dismissed", "abandoned", "session_ended"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fail(status: int, code: str, **detail) -> None:
    raise HTTPException(status, {"code": code, **detail})


def path_setting(name: str) -> Path | None:
    value = os.environ.get(name)
    return Path(value) if value else None


def seconds(name: str, default: int, parser=int) -> float:
    try:
        value = parser(os.environ.get(name, str(default)))
        return value if value > 0 and math.isfinite(value) else default
    except (ValueError, OverflowError):
        return default


def nonblank(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


async def read_object(request: Request, code: str = "bad_request") -> dict:
    def invalid_constant(_value: str) -> None:
        raise ValueError

    try:
        body = json.loads(await request.body(), parse_constant=invalid_constant)
        # Reject unpaired surrogates before any value reaches a log or a response.
        json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        fail(400, code, fieldErrors={"body": "Expected a JSON object"})
    return body


def idempotency_key(request: Request, body: dict) -> str:
    key = body.get("clientMsgId")
    if not nonblank(key) or request.headers.get("Idempotency-Key") != key:
        fail(400, "bad_request", fieldErrors={"clientMsgId": "Must match Idempotency-Key"})
    return key


def replay(state: dict, key: str, target: str, body: dict) -> dict | None:
    previous = state["receipts"].get(key)
    if previous is None:
        return None
    canonical = json.dumps(body, sort_keys=True)
    if previous["target"] != target or previous["request"] != canonical:
        fail(409, "idempotency_conflict")
    return previous["response"]


def remember(state: dict, key: str, target: str, body: dict, response: dict) -> None:
    state["receipts"][key] = {
        "target": target, "request": json.dumps(body, sort_keys=True), "response": response
    }


def pending_order(item: dict) -> tuple[str, str]:
    return item["openedAt"], item["promptId"]


def envelope(cid: str, turn: dict, kind: str, payload: dict) -> dict:
    event = {
        "version": "a2ui_v1", "type": kind, "conversationId": cid,
        "turnId": turn["turnId"], "messageId": turn["messageId"], "payload": payload,
    }
    for key in ("surfaceId", "revision", "promptId"):
        if key in payload:
            event[key] = payload[key]
    return event


def stamp_person(event: dict, person_id: str | None) -> dict:
    return event | {"personId": person_id, "payload": event["payload"] | {"personId": person_id}}


@dataclass
class SecretChallenge:
    event: dict
    deadline: float
    opened_at: str
    subscribers: set[asyncio.Queue]


class Chat:
    def __init__(self) -> None:
        directory = path_setting("HORIZON_GATEWAY_STATE_DIR")
        fixture_path = path_setting("HORIZON_AGENT_FIXTURE")
        self.fixture = json.loads(fixture_path.read_text(encoding="utf-8")) if fixture_path else {
            "conversations": [{"conversationId": "conv-1", "title": "Main"}],
        }
        self.secret_ttl = seconds("HORIZON_SECRET_TTL_SECONDS", 120)
        self.follow_up_interval = int(seconds("HORIZON_FOLLOWUP_INTERVAL_SECONDS", 180))
        self.approval_ttl = seconds("HORIZON_APPROVAL_TTL_SECONDS", 900)
        self.heartbeat = seconds("HORIZON_SSE_HEARTBEAT_SECONDS", 15, float)
        self.store = ChatStore(directory, path_setting("HORIZON_AGENT_EFFECTS"))
        if directory is not None and fixture_path is not None:
            # A different fixture on the same state dir starts a fresh
            # effects observation log; a plain restart (same fixture)
            # preserves effects, conversation state, and the journal.
            fingerprint = sha256(fixture_path.read_bytes()).hexdigest()
            marker = directory / ".fixture-fingerprint"
            previous = marker.read_text(encoding="utf-8").strip() if marker.is_file() else None
            if previous is not None and previous != fingerprint:
                self.store.reset_effects()
            marker.write_text(fingerprint, encoding="utf-8")
        self.workers: dict[str, asyncio.Task] = {}
        self.subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.secrets: dict[tuple[str, str], SecretChallenge] = {}
        self.store.flush_effects()
        for record in self.fixture.get("conversations", []):
            cid = record["conversationId"]
            if record.get("personId") and self.store.get(cid) is None:
                try:
                    self.create(cid, record.get("title", "Main"), record["personId"])
                except HTTPException as exc:
                    if exc.status_code not in (404, 409):
                        raise

    def create(self, cid: str, title: str, person_id: str) -> dict:
        state = {
            "conversationId": cid, "title": title, "updatedAt": now(), "personId": person_id,
            "entries": {}, "prompts": {}, "turns": {}, "receipts": {},
        }
        if not self.store.insert(state):
            existing = self.store.get(cid)
            if existing is not None and existing.get("personId") == person_id:
                fail(409, "conversation_conflict")
            fail(404, "not_found")
        return state

    def get(self, cid: str) -> dict:
        state = self.store.get(cid)
        if state is None:
            fail(404, "not_found")
        return state

    def scoped(self, cid: str, request: Request) -> dict:
        identity = request.app.state.identity_store.authenticate(request.state.credential)
        state = self.get(cid)
        if state.get("personId") != identity["personId"]:
            fail(404, "not_found")
        return state

    def publish(self, cid: str, cursor: int | None, event: dict) -> None:
        for queue in self.subscribers.get(cid, ()):
            if queue.full():
                # Disconnect slow consumers so they can catch up from the journal.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait((cursor, event))

    def commit(self, state: dict, event: dict | None = None, effects: tuple = ()) -> None:
        for prompt in state["prompts"].values():
            prompt.setdefault("openedAt", state["updatedAt"])
        state["updatedAt"] = now()
        if event is not None:
            event = stamp_person(event, state.get("personId"))
        cursor = self.store.save(state, event=event, effects=effects)
        if event is not None:
            self.publish(state["conversationId"], cursor, event)

    def start_worker(self, cid: str) -> None:
        task = self.workers.get(cid)
        if task is None or task.done():
            self.workers[cid] = asyncio.create_task(self.run_turns(cid))

    def enqueue(self, state: dict, text: str, key: str | None = None) -> dict:
        cid = state["conversationId"]
        plans = self.fixture.get("turns", [])
        plan_index = next((
            index for index, plan in enumerate(plans)
            if plan.get("triggerText") == text and plan.get("conversationId", cid) == cid
        ), None)
        plan = plans[plan_index] if plan_index is not None else {}
        turn_id = plan.get("turnId") or uuid4().hex
        message_id = plan.get("messageId") or f"msg-{turn_id}"
        if turn_id in state["turns"] or message_id in state["entries"]:
            turn_id = uuid4().hex
            message_id = f"msg-{turn_id}"
        state["turns"][turn_id] = {
            "turnId": turn_id, "messageId": message_id, "state": "active",
            "plan": plan_index, "step": 0, "echo": text if plan_index is None else None,
        }
        receipt = {"accepted": True, "conversationId": cid, "inputId": uuid4().hex,
                   "turnId": turn_id}
        if key is not None:
            input_id = receipt["inputId"]
            state["entries"][input_id] = {
                "kind": "message", "id": input_id, "messageId": input_id,
                "role": "user", "text": text, "clientMsgId": key, "turnId": turn_id,
            }
        return receipt

    async def run_turns(self, cid: str) -> None:
        while True:
            state = self.get(cid)
            turn = next((t for t in state["turns"].values() if t["state"] == "active"), None)
            if turn is None:
                return
            if turn["plan"] is None:
                events = [{"type": "text_delta", "text": turn["echo"]}] if turn["echo"] else []
            else:
                events = self.fixture["turns"][turn["plan"]]["events"]
            position = turn["step"]
            event = events[position] if position < len(events) else {"type": "turn_complete"}
            if event["type"] == "barrier":
                released = await self.wait_barrier(event["name"])
                # Prompt responses and new inputs can arrive while the agent waits.
                state = self.get(cid)
                turn = state["turns"][turn["turnId"]]
                if released:
                    turn["step"] += 1
                    self.commit(state)
                    continue
                event = {"type": "turn_error", "code": "barrier_timeout"}
            self.apply_event(state, turn, event)
            await asyncio.sleep(0)

    async def wait_barrier(self, name: str) -> bool:
        directory = self.store.directory
        if directory is None or Path(name).name != name or name in {"", ".", ".."}:
            return False
        barriers = directory / "barriers"
        barriers.mkdir(exist_ok=True)
        (barriers / f"{name}.reached").touch()
        try:
            async with asyncio.timeout(120):
                release = barriers / f"{name}.release"
                while not release.exists():
                    await asyncio.sleep(0.05)
        except TimeoutError:
            return False
        return True

    def apply_event(self, state: dict, turn: dict, event: dict) -> None:
        kind = event["type"]
        payload = {key: value for key, value in event.items() if key != "type"}
        if kind == "text_delta":
            mid = turn["messageId"]
            entry = state["entries"].setdefault(mid, {
                "kind": "message", "id": mid, "messageId": mid, "role": "assistant",
                "turnId": turn["turnId"], "text": "",
            })
            entry["text"] += payload["text"]
        elif kind == "surface_commit":
            surface = payload["surface"]
            config = self.fixture.get("prompts", {}).get(surface.get("promptId"), {})
            action_class = config.get("actionClass", surface.get("actionClass"))
            restricted = (
                config.get("ownerOnly") is True or surface.get("ownerOnly") is True
                or action_class in ("money", "egress", "security")
            )
            payload["surface"] = surface = surface | {"ownerOnly": restricted}
            self.commit_surface(state, turn, surface)
        elif kind == "prompt_resolved":
            prompt = state["prompts"].get(payload["promptId"])
            if prompt and prompt["revision"] == payload["revision"] and prompt["status"] == "open":
                self.settle(state, prompt, payload["settlement"])
        elif kind in {"turn_complete", "turn_error"}:
            turn["state"] = "complete" if kind == "turn_complete" else "error"
            turn.pop("echo", None)
            turn.pop("plan", None)
        turn["step"] += 1
        cid = state["conversationId"]
        data = envelope(cid, turn, kind, payload)
        if kind == "secret_prompt":
            self.open_secret(state, data)
        elif kind == "secret_prompt_closed":
            self.commit(state)
            self.close_secret((cid, data["promptId"]), payload["reason"])
        else:
            self.commit(state, data)

    def open_secret(self, state: dict, event: dict) -> None:
        cid, pid = state["conversationId"], event["promptId"]
        key = cid, pid
        if key in self.secrets:
            self.close_secret(key, "abandoned")
        journal_event = envelope(cid, event, "secret_prompt", {
            "promptId": pid, "surfaceId": event["surfaceId"], "status": "open",
        })
        state.setdefault("secretChallenges", {})[pid] = journal_event
        self.commit(state, journal_event)
        self.secrets[key] = SecretChallenge(
            event=journal_event,
            deadline=asyncio.get_running_loop().time() + self.secret_ttl,
            opened_at=state["updatedAt"],
            subscribers=set(self.subscribers.get(cid, ())),
        )

    def close_secret(self, key: tuple[str, str], reason: str) -> None:
        challenge = self.secrets.get(key)
        if challenge is None:
            return
        cid, _ = key
        self.journal_secret_close(self.get(cid), challenge.event, reason)
        del self.secrets[key]

    def journal_secret_close(self, state: dict, opened: dict, reason: str) -> None:
        pid = opened["promptId"]
        state.get("secretChallenges", {}).pop(pid, None)
        event = envelope(state["conversationId"], opened, "secret_prompt_closed", {
            "promptId": pid, "surfaceId": opened["surfaceId"],
            "reason": reason if reason in SECRET_CLOSE_REASONS else "abandoned",
        })
        self.commit(state, event)

    def pending_items(self, state: dict) -> list[dict]:
        cid = state["conversationId"]
        items = [
            {
                "conversationId": cid, "promptId": prompt["promptId"],
                "kind": prompt["kind"], "revision": prompt["revision"],
                "openedAt": prompt.get("openedAt", state["updatedAt"]),
            }
            for prompt in state["prompts"].values() if prompt["status"] == "open"
        ]
        current = asyncio.get_running_loop().time()
        items.extend(
            {
                "conversationId": cid, "promptId": pid, "kind": "secret",
                "surfaceId": challenge.event["surfaceId"], "revision": None, "openedAt": challenge.opened_at,
            }
            for (conversation_id, pid), challenge in self.secrets.items()
            if conversation_id == cid and current < challenge.deadline
        )
        return sorted(items, key=pending_order)

    def expire_secrets(self) -> None:
        current = asyncio.get_running_loop().time()
        for key, challenge in list(self.secrets.items()):
            if current >= challenge.deadline:
                self.close_secret(key, "abandoned")

    def commit_surface(self, state: dict, turn: dict, surface: dict) -> None:
        sid = surface["surfaceId"]
        revision = surface["revision"]
        old = state["entries"].get(sid)
        if old and old.get("kind") == "surface" and old["revision"] >= revision:
            return
        if old and old.get("kind") == "surface":
            old_pid = old["surface"].get("promptId")
            old_prompt = state["prompts"].get(old_pid)
            if old_prompt and old_prompt["surfaceId"] == sid and old_prompt["status"] == "open":
                old_prompt["status"] = "superseded"
        entry = state["entries"][sid] = {
            "kind": "surface", "id": sid, "surface": surface, "revision": revision,
            "turnId": turn["turnId"], "status": "open",
        }
        pid = surface.get("promptId")
        kind = surface.get("componentType")
        config = self.fixture.get("prompts", {}).get(pid, {})
        if not pid or config.get("kind", kind) != kind or not supports_prompt(kind, surface.get("props")):
            return
        old_prompt = state["prompts"].get(pid)
        if old_prompt and old_prompt["revision"] >= revision:
            entry.update(status=old_prompt["status"], settlement=old_prompt["settlement"])
            return
        if old_prompt and old_prompt["status"] == "open":
            state["entries"][old_prompt["surfaceId"]]["status"] = "superseded"
        prompt = {
            "promptId": pid, "surfaceId": sid, "kind": kind,
            "personId": state.get("personId"), "ownerOnly": surface.get("ownerOnly", False),
            "revision": revision, "status": "open", "settlement": None, "openedAt": now(),
            "turnId": turn["turnId"], "expiresAt": time() + self.approval_ttl if kind == "approval" else None,
        }
        state["prompts"][pid] = prompt

    @staticmethod
    def settle(state: dict, prompt: dict, settlement: dict, status: str = "settled") -> None:
        prompt.update(status=status, settlement=settlement)
        state["entries"][prompt["surfaceId"]].update(status=status, settlement=settlement)

    def resolve(
        self, state: dict, prompt: dict, answer: dict, display: str, body: dict | None = None,
    ) -> dict:
        cid = state["conversationId"]
        pid = prompt["promptId"]
        revision = prompt["revision"]
        status = "expired" if body is None else "settled"
        settlement = {"answer": answer, "displayText": display, "settledAt": now()}
        self.settle(state, prompt, settlement, status)
        effects = [{
            "effect": "prompt_response", "conversationId": cid, "promptId": pid,
            "promptRevision": revision, "answer": answer,
        }]
        result = {
            "promptId": pid, "promptRevision": revision, "status": status,
            "settlement": settlement, "followUpTurnId": None,
        }
        config = self.fixture.get("prompts", {}).get(pid, {})
        if body is not None:
            key = body["clientMsgId"]
            effects[0]["clientMsgId"] = key
            if prompt["kind"] == "approval" and answer["decision"] == "approve":
                effects.extend({
                    "effect": "protected_action", "conversationId": cid, "promptId": pid,
                    "action": action,
                } for action in config.get("gatedActions", []))
            follow_up = self.enqueue(state, config.get("followUpTriggerText", ""))
            result["followUpTurnId"] = follow_up["turnId"]
            remember(state, key, f"prompt:{pid}", body, result)
        event = envelope(cid, state["turns"][prompt["turnId"]], "prompt_resolved", {
            "promptId": pid, "surfaceId": prompt["surfaceId"], "revision": revision,
            "status": status, "settlement": settlement, "followUpTurnId": result["followUpTurnId"],
        })
        self.commit(state, event, tuple(effects))
        if body is not None:
            self.start_worker(cid)
        return result

    def expire_approvals(self, state: dict) -> None:
        for prompt in state["prompts"].values():
            deadline = prompt["expiresAt"]
            if prompt["status"] == "open" and deadline is not None and time() >= deadline:
                self.resolve(state, prompt, {"kind": "decision", "decision": "deny"}, "Deny")

    async def sweep(self) -> None:
        while True:
            self.expire_secrets()
            for state in self.store.conversations():
                self.expire_approvals(state)
            await asyncio.sleep(0.25)

    def stream(self, cid: str, cursor: int, identity_store: IdentityStore, token: str) -> StreamingResponse:
        async def records():
            queue: asyncio.Queue = asyncio.Queue(maxsize=256)
            self.subscribers[cid].add(queue)
            try:
                for item in self.store.events_after(cid, cursor):
                    identity_store.authenticate(token)
                    yield frame(*item)
                loop = asyncio.get_running_loop()
                heartbeat_at = loop.time() + self.heartbeat
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), min(self.heartbeat, 0.25))
                    except TimeoutError:
                        identity_store.authenticate(token)
                        if loop.time() >= heartbeat_at:
                            yield ":hb\n\n"
                            heartbeat_at = loop.time() + self.heartbeat
                        continue
                    if item is None:
                        return
                    identity_store.authenticate(token)
                    yield frame(*item)
            except HTTPException:
                return
            finally:
                subscribers = self.subscribers[cid]
                subscribers.discard(queue)
                if not subscribers:
                    del self.subscribers[cid]
                for key, challenge in list(self.secrets.items()):
                    if queue in challenge.subscribers:
                        challenge.subscribers.remove(queue)
                        if not challenge.subscribers:
                            self.close_secret(key, "session_ended")

        return StreamingResponse(
            records(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


def frame(cursor: int | None, event: dict) -> str:
    identifier = f"id: {cursor}\n" if cursor is not None else ""
    return f"{identifier}data: {json.dumps(event, ensure_ascii=False)}\n\n"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.identity_store = IdentityStore.from_env()
    chat = app.state.chat = Chat()
    for state in chat.store.conversations():
        # A restarted gateway has lost the process-local challenges.
        for opened in list(state.get("secretChallenges", {}).values()):
            chat.journal_secret_close(state, opened, "session_ended")
        if any(turn["state"] == "active" for turn in state["turns"].values()):
            chat.start_worker(state["conversationId"])
    expiry = asyncio.create_task(chat.sweep())
    try:
        yield
    finally:
        expiry.cancel()
        for task in chat.workers.values():
            task.cancel()
        await asyncio.gather(expiry, *chat.workers.values(), return_exceptions=True)
        chat.store.db.close()
        app.state.identity_store = None


def summarize(state: dict, pending_count: int = 0) -> dict:
    return {key: state[key] for key in ("conversationId", "title", "updatedAt")} | {
        "pendingCount": pending_count, "personId": state.get("personId"),
    }


@router.get("")
async def conversations(request: Request) -> dict:
    chat = request.app.state.chat
    person_id = request.state.identity["personId"]
    states = [state for state in chat.store.conversations() if state.get("personId") == person_id]
    summaries = []
    pending = []
    for state in states:
        chat.expire_approvals(state)
        items = chat.pending_items(state)
        summaries.append(summarize(state, len(items)))
        pending.extend(items)
    return {
        "conversations": summaries, "pendingCount": len(pending),
        "pendingItems": sorted(pending, key=pending_order),
        "followUpIntervalSeconds": chat.follow_up_interval,
    }


@router.post("", status_code=201)
async def create_conversation(request: Request) -> dict:
    body = await read_object(request)
    title = body.get("title", "New conversation")
    cid = body.get("conversationId", uuid4().hex)
    invalid = {key: "Expected a nonempty string" for key, value in (
        ("title", title), ("conversationId", cid)
    ) if not nonblank(value)}
    if invalid:
        fail(400, "bad_request", fieldErrors=invalid)
    chat = request.app.state.chat
    person_id = request.app.state.identity_store.authenticate(request.state.credential)["personId"]
    return summarize(chat.create(cid, title, person_id))


@router.get("/{cid}")
@router.get("/{cid}/sync")
async def snapshot(request: Request, cid: str) -> dict:
    chat = request.app.state.chat
    state = chat.scoped(cid, request)
    chat.expire_approvals(state)
    turns = [
        {key: turn[key] for key in ("turnId", "messageId", "state")}
        for turn in state["turns"].values()
    ]
    pending = chat.pending_items(state)
    return summarize(state, len(pending)) | {
        "pendingItems": pending,
        "followUpIntervalSeconds": chat.follow_up_interval,
        "entries": list(state["entries"].values()),
        "promptStates": list(state["prompts"].values()),
        "activeTurns": [turn for turn in turns if turn["state"] == "active"],
        "finishedTurns": [turn for turn in turns if turn["state"] != "active"],
        "eventWatermark": chat.store.watermark(cid),
    }


@router.post("/{cid}/messages", status_code=202)
async def message(request: Request, cid: str) -> dict:
    body = await read_object(request)
    key = idempotency_key(request, body)
    chat = request.app.state.chat
    state = chat.scoped(cid, request)
    previous = replay(state, key, "message", body)
    if previous is not None:
        chat.store.flush_effects()
        if state["turns"][previous["turnId"]]["state"] == "active":
            chat.start_worker(cid)
        return previous
    errors = {}
    if not nonblank(body.get("text")):
        errors["text"] = "Expected nonempty text"
    try:
        queued_at = datetime.fromisoformat(body.get("queuedAt"))
        if queued_at.tzinfo is None:
            raise ValueError
    except (ValueError, TypeError):
        errors["queuedAt"] = "Expected an ISO 8601 timestamp with a timezone"
    errors.update({field: "Unknown field" for field in body.keys() - {"clientMsgId", "text", "queuedAt"}})
    if errors:
        fail(400, "bad_request", fieldErrors=errors)
    receipt = chat.enqueue(state, body["text"], key)
    remember(state, key, "message", body, receipt)
    chat.commit(state, effects=({
        "effect": "turn_started", "conversationId": cid, "clientMsgId": key,
        "inputId": receipt["inputId"], "turnId": receipt["turnId"],
    },))
    chat.start_worker(cid)
    return receipt


@router.get("/{cid}/stream")
@router.get("/{cid}/events")
async def events(request: Request, cid: str, after: str | None = None) -> StreamingResponse:
    chat = request.app.state.chat
    chat.scoped(cid, request)
    reference = request.headers.get("Last-Event-ID", "") if after is None else after
    if not reference:
        return chat.stream(cid, 0, request.app.state.identity_store, request.state.credential)
    if reference.isascii() and reference.isdecimal() and len(reference) <= 19:
        cursor = int(reference)
        if cursor <= 2**63 - 1 and chat.store.has_cursor(cid, cursor):
            return chat.stream(cid, cursor, request.app.state.identity_store, request.state.credential)
    fail(409, "unknown_cursor", resyncRequired=True)


@router.post("/{cid}/prompts/{pid}/responses")
async def prompt_response(request: Request, cid: str, pid: str) -> dict:
    body = await read_object(request, "invalid_answer")
    key = idempotency_key(request, body)
    chat = request.app.state.chat
    state = chat.scoped(cid, request)
    previous = replay(state, key, f"prompt:{pid}", body)
    if previous is not None:
        chat.store.flush_effects()
        if state["turns"][previous["followUpTurnId"]]["state"] == "active":
            chat.start_worker(cid)
        return previous
    prompt = state["prompts"].get(pid)
    if prompt is None:
        if pid in chat.fixture.get("prompts", {}):
            fail(409, "unrelated")
        fail(404, "not_found")
    chat.expire_approvals(state)
    revision = body.get("promptRevision")
    errors = {field: "Unknown field" for field in body.keys() - {"clientMsgId", "promptRevision", "answer"}}
    if type(revision) is not int:
        errors["promptRevision"] = "Expected an integer"
    if errors:
        fail(400, "invalid_answer", fieldErrors=errors)
    if revision != prompt["revision"]:
        fail(409, "stale_revision")
    if prompt["status"] == "superseded":
        fail(409, "prompt_conflict")
    if prompt["status"] != "open":
        fail(409, "settled")
    props = state["entries"][prompt["surfaceId"]]["surface"]["props"]
    answer, display, errors = validate_answer(prompt["kind"], props, body.get("answer"))
    if errors:
        fail(400, "invalid_answer", fieldErrors=errors)
    if (request.state.identity["role"] != "OWNER" and prompt.get("ownerOnly")
            and answer.get("decision") == "approve"):
        raise error(403, "owner_only")
    return chat.resolve(state, prompt, answer, display, body)


@router.post("/{cid}/secret-prompts/{pid}/response")
async def secret_response(request: Request, cid: str, pid: str) -> dict:
    if request.url.scheme != "https":
        fail(403, "https_required")
    body = await read_object(request)
    chat = request.app.state.chat
    chat.scoped(cid, request)
    key = cid, pid
    chat.expire_secrets()
    if key not in chat.secrets:
        fail(410, "challenge_unavailable")
    errors = {
        field: "Expected nonempty text"
        for field in ("clientMsgId", "value") if not nonblank(body.get(field))
    }
    if body.keys() - {"clientMsgId", "value"}:
        errors["body"] = "Unexpected fields"
    if errors:
        fail(400, "bad_request", fieldErrors=errors)
    digest = sha256(body["value"].encode("utf-8")).hexdigest()
    chat.close_secret(key, "submitted")
    chat.store.record_effect({
        "effect": "secret_received", "conversationId": cid, "promptId": pid, "sha256": digest,
    })
    return {"promptId": pid, "status": "accepted"}


@router.delete("/{cid}/secret-prompts/{pid}", status_code=204)
async def dismiss_secret(request: Request, cid: str, pid: str) -> None:
    chat = request.app.state.chat
    chat.scoped(cid, request)
    chat.expire_secrets()
    chat.close_secret((cid, pid), "dismissed")
