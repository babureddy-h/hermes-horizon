"""Fixture-backed conversation execution and replayable A2UI streams."""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from horizon_gateway.chat_store import ChatStore

router = APIRouter(prefix="/v1/conversations")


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


def pending_count(state: dict) -> int:
    return sum(prompt["status"] == "open" for prompt in state["prompts"].values())


def envelope(cid: str, turn: dict, kind: str, payload: dict) -> dict:
    event = {
        "version": "a2ui_v1", "type": kind, "conversationId": cid,
        "turnId": turn["turnId"], "messageId": turn["messageId"], "payload": payload,
    }
    for key in ("surfaceId", "revision", "promptId"):
        if key in payload:
            event[key] = payload[key]
    return event


class Chat:
    def __init__(self) -> None:
        directory = path_setting("HORIZON_GATEWAY_STATE_DIR")
        fixture_path = path_setting("HORIZON_AGENT_FIXTURE")
        self.fixture = json.loads(fixture_path.read_text(encoding="utf-8")) if fixture_path else {
            "conversations": [{"conversationId": "conv-1", "title": "Main"}],
        }
        self.heartbeat = seconds("HORIZON_SSE_HEARTBEAT_SECONDS", 15, float)
        self.store = ChatStore(directory, path_setting("HORIZON_AGENT_EFFECTS"))
        self.workers: dict[str, asyncio.Task] = {}
        self.subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.store.flush_effects()
        for record in self.fixture.get("conversations", []):
            cid = record["conversationId"]
            if self.store.get(cid) is None:
                self.create(cid, record.get("title", "Main"))

    def create(self, cid: str, title: str) -> dict:
        state = {
            "conversationId": cid, "title": title, "updatedAt": now(),
            "entries": {}, "prompts": {}, "turns": {}, "receipts": {},
        }
        self.store.save(state)
        return state

    def get(self, cid: str) -> dict:
        state = self.store.get(cid)
        if state is None:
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
        state["updatedAt"] = now()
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
            sid = surface["surfaceId"]
            state["entries"][sid] = {
                "kind": "surface", "id": sid, "surface": surface,
                "revision": surface["revision"], "turnId": turn["turnId"], "status": "open",
            }
        elif kind in {"turn_complete", "turn_error"}:
            turn["state"] = "complete" if kind == "turn_complete" else "error"
            turn.pop("echo", None)
            turn.pop("plan", None)
        turn["step"] += 1
        self.commit(state, envelope(state["conversationId"], turn, kind, payload))

    def stream(self, cid: str, cursor: int) -> StreamingResponse:
        async def records():
            queue: asyncio.Queue = asyncio.Queue(maxsize=256)
            self.subscribers[cid].add(queue)
            try:
                for item in self.store.events_after(cid, cursor):
                    yield frame(*item)
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), self.heartbeat)
                    except TimeoutError:
                        yield ":hb\n\n"
                        continue
                    if item is None:
                        return
                    yield frame(*item)
            finally:
                subscribers = self.subscribers[cid]
                subscribers.discard(queue)
                if not subscribers:
                    del self.subscribers[cid]

        return StreamingResponse(
            records(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


def frame(cursor: int | None, event: dict) -> str:
    identifier = f"id: {cursor}\n" if cursor is not None else ""
    return f"{identifier}data: {json.dumps(event, ensure_ascii=False)}\n\n"


@asynccontextmanager
async def lifespan(app: FastAPI):
    chat = app.state.chat = Chat()
    for state in chat.store.conversations():
        if any(turn["state"] == "active" for turn in state["turns"].values()):
            chat.start_worker(state["conversationId"])
    try:
        yield
    finally:
        for task in chat.workers.values():
            task.cancel()
        await asyncio.gather(*chat.workers.values(), return_exceptions=True)
        chat.store.db.close()


def summarize(state: dict) -> dict:
    return {key: state[key] for key in ("conversationId", "title", "updatedAt")} | {
        "pendingCount": pending_count(state),
    }


@router.get("")
async def conversations(request: Request) -> dict:
    return {"conversations": [summarize(state) for state in request.app.state.chat.store.conversations()]}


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
    if chat.store.get(cid) is not None:
        fail(409, "conversation_conflict")
    return summarize(chat.create(cid, title))


@router.get("/{cid}")
async def snapshot(request: Request, cid: str) -> dict:
    chat = request.app.state.chat
    state = chat.get(cid)
    return summarize(state) | {
        "entries": list(state["entries"].values()),
        "promptStates": list(state["prompts"].values()),
        "activeTurns": [
            {key: turn[key] for key in ("turnId", "messageId", "state")}
            for turn in state["turns"].values()
        ],
        "eventWatermark": chat.store.watermark(cid),
    }


@router.post("/{cid}/messages", status_code=202)
async def message(request: Request, cid: str) -> dict:
    body = await read_object(request)
    key = idempotency_key(request, body)
    chat = request.app.state.chat
    state = chat.get(cid)
    previous = replay(state, key, "message", body)
    if previous is not None:
        chat.store.flush_effects()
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
    chat.get(cid)
    reference = request.headers.get("Last-Event-ID", "") if after is None else after
    if not reference:
        return chat.stream(cid, 0)
    if reference.isascii() and reference.isdecimal() and len(reference) <= 19:
        cursor = int(reference)
        if cursor <= 2**63 - 1 and chat.store.has_cursor(cid, cursor):
            return chat.stream(cid, cursor)
    fail(409, "unknown_cursor", resyncRequired=True)
