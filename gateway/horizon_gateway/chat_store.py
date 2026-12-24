"""Transactional conversation state, event journal, and fixture effect outbox."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet


def append_request(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")


def history_cipher(directory: Path | None) -> Fernet:
    if directory is None:
        return Fernet(Fernet.generate_key())
    directory = directory.resolve()
    configured = os.environ.get("HORIZON_CHAT_KEY_FILE")
    key_path = Path(configured) if configured else directory.with_name(directory.name + ".chat.key")
    if not key_path.exists():
        if (directory / "chat.sqlite3").is_file():
            with closing(sqlite3.connect(directory / "chat.sqlite3")) as db:
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
                for table, column in (("conversations", "state"), ("events", "event")):
                    if table in tables and db.execute(
                        f"SELECT 1 FROM {table} WHERE typeof({column}) = 'blob' LIMIT 1"
                    ).fetchone() and not key_path.exists():
                        raise RuntimeError("Encrypted history key is missing")
        with NamedTemporaryFile(dir=key_path.parent) as temporary:
            temporary.write(Fernet.generate_key())
            temporary.flush()
            os.fsync(temporary.fileno())
            try:
                os.link(temporary.name, key_path)
            except FileExistsError:
                pass
    return Fernet(key_path.read_bytes())


class ChatStore:
    def __init__(self, directory: Path | None, effects: Path | None) -> None:
        self.directory = directory
        self.effects = effects
        database = ":memory:"
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "chat.sqlite3"
            self.cipher = history_cipher(directory)
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            database = str(path)
        else:
            self.cipher = history_cipher(None)
        self.db = sqlite3.connect(database)
        self.db.execute("PRAGMA secure_delete = ON")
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

        self._encrypt_existing_history()

    def _encrypt_existing_history(self) -> None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for table, column in (("conversations", "state"), ("events", "event")):
                rows = self.db.execute(
                    f"SELECT rowid, {column} FROM {table} WHERE typeof({column}) = 'text'"
                ).fetchall()
                self.db.executemany(
                    f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                    [(self.cipher.encrypt(value.encode()), rowid) for rowid, value in rows],
                )
            if self.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                # Remove pre-migration WAL frames once the write transaction commits.
                checkpoint = True
            else:
                checkpoint = False
        if checkpoint:
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _seal(self, value: dict) -> bytes:
        return self.cipher.encrypt(json.dumps(value).encode())

    def _open(self, value: bytes) -> dict:
        return json.loads(self.cipher.decrypt(value))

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
        return self._open(row[0]) if row else None

    def conversations(self) -> list[dict]:
        rows = self.db.execute("SELECT state FROM conversations ORDER BY rowid")
        return [self._open(row[0]) for row in rows]

    def insert(self, state: dict) -> bool:
        with self.db:
            result = self.db.execute(
                "INSERT OR IGNORE INTO conversations VALUES (?, ?)",
                (state["conversationId"], self._seal(state)),
            )
        return result.rowcount == 1

    def save(
        self, state: dict, *, event: dict | None = None, effects: tuple[dict, ...] = ()
    ) -> int | None:
        cid = state["conversationId"]
        cursor = None
        with self.db:
            self.db.execute(
                """INSERT INTO conversations VALUES (?, ?)
                   ON CONFLICT(cid) DO UPDATE SET state = excluded.state""",
                (cid, self._seal(state)),
            )
            if event is not None:
                cursor = self.db.execute(
                    "INSERT INTO events(cid, event) VALUES (?, ?)",
                    (cid, self._seal(event)),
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
        return [(key, self._open(event)) for key, event in rows]
