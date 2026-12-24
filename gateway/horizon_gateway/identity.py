"""Shared SQLite identity state for the gateway and the local access panel."""

from __future__ import annotations

import hmac
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import uuid4

from fastapi import HTTPException

MESSAGES = {
    "unauthorized": "A valid device token is required.",
    "device_revoked": "device revoked — reconnect or contact the administrator",
    "access_revoked": "access revoked — contact the administrator",
    "host_locked_out": "access locked out — owner re-pairing required at the Mac",
    "owner_only": "This is an owner-only action.",
    "physical_required": "Physical access to the Mac is required.",
    "challenge_invalid": "This pairing challenge is invalid or has already been used.",
    "challenge_expired": "This pairing challenge has expired. Request a new one at the Mac.",
    "invite_invalid": "This invite code is invalid.",
    "invite_used": "This invite code has already been used.",
    "invite_expired": "This invite code has expired. Ask the owner for a new code.",
    "invite_revoked": "This invite code has been revoked.",
    "device_already_bound": "This person or device already has an active binding.",
    "not_found": "The requested record does not exist.",
    "bad_request": "Required fields must be nonempty strings.",
}


def error(status: int, code: str) -> HTTPException:
    return HTTPException(
        status, {"code": code, "message": MESSAGES[code]},
        headers={"WWW-Authenticate": "Bearer"} if status == 401 else None,
    )


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def clock() -> float:
    clock_file = os.environ.get("HORIZON_TEST_CLOCK_FILE")
    if os.environ.get("HORIZON_TEST_HOOKS") == "1" and clock_file:
        return float(Path(clock_file).read_text())
    return time()


def required(body: dict, key: str, default: str | None = None) -> str:
    value = body.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise error(400, "bad_request")
    return value.strip()


SCHEMA = """
CREATE TABLE IF NOT EXISTS host (
    id INTEGER PRIMARY KEY CHECK (id = 1), epoch INTEGER NOT NULL, locked INTEGER NOT NULL
);
INSERT OR IGNORE INTO host VALUES (1, 0, 0);
CREATE TABLE IF NOT EXISTS persons (
    personId TEXT PRIMARY KEY, displayName TEXT NOT NULL, label TEXT NOT NULL,
    role TEXT NOT NULL, revokedAt TEXT, UNIQUE(role, label)
);
CREATE TABLE IF NOT EXISTS devices (
    deviceId TEXT PRIMARY KEY, personId TEXT NOT NULL REFERENCES persons(personId),
    name TEXT NOT NULL, pairedAt TEXT NOT NULL, revokedAt TEXT,
    tokenHash TEXT NOT NULL UNIQUE, epoch INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (
    inviteId TEXT PRIMARY KEY, personLabel TEXT NOT NULL, codeHash TEXT NOT NULL UNIQUE,
    issuedAt REAL NOT NULL, expiresAt REAL NOT NULL, usedAt REAL, revokedAt REAL
);
CREATE TABLE IF NOT EXISTS challenges (
    challengeId TEXT PRIMARY KEY, codeHash TEXT NOT NULL, expiresAt REAL NOT NULL,
    epoch INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, subject TEXT, detail TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit log is append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit log is append-only');
END;
"""


class IdentityStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        with closing(self.connect()) as db:
            db.executescript(SCHEMA)

    @classmethod
    def from_env(cls) -> IdentityStore | None:
        path = os.environ.get("HORIZON_IDENTITY_DB")
        directory = os.environ.get("HORIZON_GATEWAY_STATE_DIR")
        if path or directory:
            return cls(Path(path) if path else Path(directory) / "identity.db")
        return None

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self, *, write: bool = True):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def host(db: sqlite3.Connection) -> sqlite3.Row:
        return db.execute("SELECT epoch, locked FROM host").fetchone()

    @staticmethod
    def audit(db: sqlite3.Connection, actor: str, action: str, subject: str | None = None,
              detail: str | None = None):
        db.execute(
            "INSERT INTO audit_log(ts, actor, action, subject, detail) VALUES (?, ?, ?, ?, ?)",
            (timestamp(clock()), actor, action, subject, detail),
        )

    def authenticate(self, token: str | None, db: sqlite3.Connection | None = None) -> dict:
        if not token:
            raise error(401, "unauthorized")
        if db is None:
            with self.transaction(write=False) as connection:
                return self.authenticate(token, connection)
        row = db.execute("""
            SELECT p.personId, p.displayName, p.role, p.revokedAt AS personRevoked,
                   d.deviceId, d.revokedAt AS deviceRevoked, d.epoch,
                   host.epoch AS hostEpoch, host.locked
            FROM devices d JOIN persons p USING (personId) CROSS JOIN host
            WHERE tokenHash = ?
        """, (digest(token),)).fetchone()
        if row is None:
            raise error(401, "unauthorized")
        if row["locked"] or row["epoch"] != row["hostEpoch"]:
            raise error(401, "host_locked_out")
        if row["personRevoked"] is not None:
            raise error(401, "access_revoked")
        if row["deviceRevoked"] is not None:
            raise error(401, "device_revoked")
        return {key: row[key] for key in ("personId", "displayName", "role", "deviceId")}

    def issue_invite(self, label: str, actor: str) -> dict:
        invite_id, code, issued = uuid4().hex, secrets.token_urlsafe(24), clock()
        expires = issued + 3600
        with self.transaction() as db:
            db.execute("INSERT INTO invites VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                       (invite_id, label, digest(code), issued, expires))
            self.audit(db, actor, "invite_issued", invite_id, label)
        return {"inviteId": invite_id, "personLabel": label, "code": code,
                "issuedAt": timestamp(issued), "expiresAt": timestamp(expires)}

    @staticmethod
    def invite_status(row: sqlite3.Row, current: float) -> str:
        if row["revokedAt"] is not None:
            return "revoked"
        if row["usedAt"] is not None:
            return "used"
        return "expired" if current >= row["expiresAt"] else "active"

    def bind(self, db: sqlite3.Connection, label: str, role: str, name: str,
             device_id: str, epoch: int) -> dict:
        key = label.casefold()
        person = db.execute("SELECT personId FROM persons WHERE role=? AND label=?",
                            (role, key)).fetchone()
        person_id = person["personId"] if person else uuid4().hex
        occupied = db.execute("""
            SELECT 1 FROM devices WHERE deviceId = ?
                OR (personId = ? AND epoch = ? AND revokedAt IS NULL)
        """, (device_id, person_id, epoch)).fetchone()
        if occupied:
            raise error(409, "device_already_bound")
        db.execute("""
            INSERT INTO persons VALUES (?, ?, ?, ?, NULL)
            ON CONFLICT(personId) DO UPDATE SET revokedAt = NULL
        """, (person_id, label, key, role))
        credential = secrets.token_urlsafe(32)
        db.execute("INSERT INTO devices VALUES (?, ?, ?, ?, NULL, ?, ?)",
                   (device_id, person_id, name, timestamp(clock()), digest(credential), epoch))
        return {"personId": person_id, "role": role, "deviceId": device_id,
                "deviceName": name, "token": credential}

    def redeem(self, body: dict) -> dict:
        with self.transaction() as db:
            host = self.host(db)
            if host["locked"]:
                raise error(403, "host_locked_out")
            code = body.get("code")
            if not isinstance(code, str):
                raise error(410, "invite_invalid")
            invite = db.execute("SELECT * FROM invites WHERE codeHash = ?",
                                (digest(code),)).fetchone()
            if not invite:
                raise error(410, "invite_invalid")
            current = clock()
            status = self.invite_status(invite, current)
            if status != "active":
                raise error(410, f"invite_{status}")
            result = self.bind(db, invite["personLabel"], "SECONDARY",
                               required(body, "deviceName"), required(body, "deviceId", uuid4().hex),
                               host["epoch"])
            db.execute("UPDATE invites SET usedAt=? WHERE inviteId=?",
                       (current, invite["inviteId"]))
            self.audit(db, result["personId"], "invite_redeemed", invite["inviteId"])
            self.audit(db, result["personId"], "device_paired", result["deviceId"])
            return result

    def issue_challenge(self, ttl: float, actor: str) -> dict:
        challenge_id, code = uuid4().hex, secrets.token_urlsafe(24)
        expires = clock() + ttl
        with self.transaction() as db:
            db.execute("DELETE FROM challenges")
            db.execute("INSERT INTO challenges VALUES (?, ?, ?, ?, 0)",
                       (challenge_id, digest(code), expires, self.host(db)["epoch"]))
            self.audit(db, actor, "owner_pairing_challenge_issued", challenge_id)
        return {"challengeId": challenge_id, "code": code, "expiresAt": timestamp(expires)}

    def pair_owner(self, body: dict) -> dict:
        challenge_id, code = body.get("challengeId"), body.get("code")
        if not isinstance(challenge_id, str) or not isinstance(code, str):
            raise error(403, "challenge_invalid")
        with self.transaction() as db:
            host = self.host(db)
            row = db.execute("SELECT * FROM challenges WHERE challengeId=?",
                             (challenge_id,)).fetchone()
            if (row is None or row["used"] or row["epoch"] != host["epoch"]
                    or not hmac.compare_digest(row["codeHash"], digest(code))):
                raise error(403, "challenge_invalid")
            if clock() >= row["expiresAt"]:
                raise error(410, "challenge_expired")
            result = self.bind(db, "Owner", "OWNER", required(body, "deviceName"),
                               required(body, "deviceId", uuid4().hex), host["epoch"])
            db.execute("UPDATE challenges SET used=1 WHERE challengeId=?", (challenge_id,))
            db.execute("UPDATE host SET locked=0 WHERE id=1")
            self.audit(db, result["personId"], "owner_paired", result["deviceId"])
            return result

    def kill_switch(self, actor: str, token: str | None = None) -> dict:
        with self.transaction() as db:
            if token is not None:
                identity = self.authenticate(token, db)
                if identity["role"] != "OWNER":
                    raise error(403, "owner_only")
            db.execute("UPDATE host SET epoch=epoch+1, locked=1 WHERE id=1")
            epoch = self.host(db)["epoch"]
            self.audit(db, actor, "kill_switch")
            return {"epoch": epoch, "activatedAt": timestamp(clock())}

    def revoke(self, kind: str, record_id: str, actor: str) -> dict:
        table, field = {"invite": ("invites", "inviteId"), "device": ("devices", "deviceId"),
                        "person": ("persons", "personId")}[kind]
        current = clock()
        revoked = timestamp(current)
        with self.transaction() as db:
            row = db.execute(f"SELECT revokedAt FROM {table} WHERE {field}=?", (record_id,)).fetchone()
            if row is None:
                raise error(404, "not_found")
            if row["revokedAt"] is not None:
                revoked = timestamp(row["revokedAt"]) if kind == "invite" else row["revokedAt"]
            else:
                db.execute(f"UPDATE {table} SET revokedAt=? WHERE {field}=?",
                           (current if kind == "invite" else revoked, record_id))
                if kind == "person":
                    db.execute("UPDATE devices SET revokedAt=coalesce(revokedAt, ?) WHERE personId=?",
                               (revoked, record_id))
                self.audit(db, actor, f"{kind}_revoked", record_id)
        return {field: record_id, "status": "revoked", "revokedAt": revoked}

    def state(self, challenge: dict | None = None) -> dict:
        with self.transaction(write=False) as db:
            epoch = self.host(db)["epoch"]
            persons = []
            for row in db.execute("SELECT personId, displayName, role, revokedAt FROM persons"):
                person = dict(row)
                person["status"] = "revoked" if person.pop("revokedAt") else "active"
                devices = db.execute("""
                    SELECT deviceId, name, pairedAt, revokedAt, epoch FROM devices WHERE personId=?
                """, (person["personId"],))
                person["devices"] = []
                for device_row in devices:
                    device = dict(device_row)
                    old_epoch = device.pop("epoch") != epoch
                    device["status"] = "revoked" if old_epoch or device["revokedAt"] else "active"
                    person["devices"].append(device)
                persons.append(person)
            current = clock()
            invites = []
            for row in db.execute("SELECT * FROM invites"):
                invite = {key: row[key] for key in ("inviteId", "personLabel")}
                invite["status"] = self.invite_status(row, current)
                invite.update({key: timestamp(row[key]) for key in
                               ("issuedAt", "expiresAt", "usedAt", "revokedAt")
                               if row[key] is not None})
                invites.append(invite)
            if challenge:
                row = db.execute("SELECT * FROM challenges WHERE challengeId=?",
                                 (challenge["challengeId"],)).fetchone()
                if row is None or row["used"] or row["epoch"] != epoch or current >= row["expiresAt"]:
                    challenge = None
            return {"persons": persons, "invites": invites, "audit": self.entries(db),
                    "epoch": epoch, "ownerPairingChallenge": challenge}

    def entries(self, db: sqlite3.Connection | None = None) -> list[dict]:
        if db is None:
            with self.transaction(write=False) as connection:
                return self.entries(connection)
        return [dict(row) for row in db.execute("SELECT * FROM audit_log ORDER BY id")]
