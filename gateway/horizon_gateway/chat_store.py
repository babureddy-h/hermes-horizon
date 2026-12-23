"""Transactional conversation state, event journal, and fixture effect outbox."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path


def append_request(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")


class ChatStore:
    def __init__(self, directory: Path | None, effects: Path | None) -> None:
        self.directory = directory
        self.effects = effects
        database = ":memory:"
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "chat.sqlite3"
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            database = str(path)
        self.db = sqlite3.connect(database)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                cid TEXT PRIMARY KEY, state TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                cursor INTEGER PRIMARY KEY, cid TEXT NOT NULL, event TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS events_by_conversation ON events(cid, cursor);
            CREATE TABLE IF NOT EXISTS effects (event TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS effect_position (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                sequence INTEGER NOT NULL, offset INTEGER NOT NULL
            );
        """)

    def reset_effects(self) -> None:
        """Start a fresh effects observation log (state/journal persist)."""
        if self.effects is None:
            return
        with self.db:
            self.db.execute("DELETE FROM effects")
            self.db.execute("DELETE FROM effect_position")
        self.effects.parent.mkdir(parents=True, exist_ok=True)
        with self.effects.open("w", encoding="utf-8"):
            pass

    def get(self, cid: str) -> dict | None:
        row = self.db.execute(
            "SELECT state FROM conversations WHERE cid = ?", (cid,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def conversations(self) -> list[dict]:
        rows = self.db.execute("SELECT state FROM conversations ORDER BY rowid")
        return [json.loads(row[0]) for row in rows]

    def save(
        self, state: dict, *, event: dict | None = None, effects: tuple[dict, ...] = ()
    ) -> int | None:
        cid = state["conversationId"]
        cursor = None
        with self.db:
            self.db.execute(
                """INSERT INTO conversations VALUES (?, ?)
                   ON CONFLICT(cid) DO UPDATE SET state = excluded.state""",
                (cid, json.dumps(state)),
            )
            if event is not None:
                cursor = self.db.execute(
                    "INSERT INTO events(cid, event) VALUES (?, ?)",
                    (cid, json.dumps(event)),
                ).lastrowid
            self._enqueue_effects(effects)
        self.flush_effects()
        return cursor

    def record_effect(self, event: dict) -> None:
        with self.db:
            self._enqueue_effects((event,))
        self.flush_effects()

    def _enqueue_effects(self, effects: tuple[dict, ...]) -> None:
        if self.effects is not None:
            self.db.executemany(
                "INSERT INTO effects(event) VALUES (?)",
                [(json.dumps(effect),) for effect in effects],
            )

    def flush_effects(self) -> None:
        if self.effects is None:
            return
        with self.db:
            # Hold the database write lock while reconciling the JSONL projection.
            # If a crash interrupts an append, the next flush retries at the same offset.
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT sequence, offset FROM effect_position").fetchone()
            sequence, offset = row or (0, 0)
            pending = self.db.execute(
                "SELECT rowid, event FROM effects WHERE rowid > ? ORDER BY rowid", (sequence,)
            ).fetchall()
            if not pending:
                return
            self.effects.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.effects, os.O_CREAT | os.O_RDWR, 0o600)
            with os.fdopen(fd, "r+b") as stream:
                if row is None:
                    # Checkpoint the initial offset before writing any projection bytes.
                    stream.seek(0, os.SEEK_END)
                    self.db.execute(
                        "INSERT INTO effect_position VALUES (1, 0, ?)", (stream.tell(),)
                    )
                else:
                    stream.seek(offset)
                    payload = "".join(event + "\n" for _, event in pending).encode("utf-8")
                    if stream.read() != payload:
                        stream.seek(offset)
                        stream.write(payload)
                        stream.truncate()
                    stream.flush()
                    os.fsync(stream.fileno())
                    self.db.execute(
                        "UPDATE effect_position SET sequence = ?, offset = ?",
                        (pending[-1][0], offset + len(payload)),
                    )
        if row is None:
            self.flush_effects()

    def watermark(self, cid: str) -> str:
        cursor = self.db.execute(
            "SELECT max(cursor) FROM events WHERE cid = ?", (cid,)
        ).fetchone()[0]
        return str(cursor) if cursor is not None else ""

    def has_cursor(self, cid: str, cursor: int) -> bool:
        return self.db.execute(
            "SELECT 1 FROM events WHERE cid = ? AND cursor = ?", (cid, cursor)
        ).fetchone() is not None

    def events_after(self, cid: str, cursor: int) -> list[tuple[int, dict]]:
        rows = self.db.execute(
            "SELECT cursor, event FROM events WHERE cid = ? AND cursor > ? ORDER BY cursor",
            (cid, cursor),
        )
        return [(key, json.loads(event)) for key, event in rows]
