"""Fixture gateway process manager + HTTPS helpers for Batch B003 / F02.

Runs the real ``horizon_gateway.main:app`` over loopback HTTPS with the
repo's self-signed dev certificate. Never touches the public internet and
never reads or prints real secrets: each gateway gets a fresh random bearer
token generated at runtime.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

import httpx

from .adb_utils import HarnessError, run_cmd

CERT_REL = Path("gateway/certs/dev-cert.pem")
KEY_REL = Path("gateway/certs/dev-key.pem")


def free_port() -> int:
    """Bind an ephemeral loopback TCP port and return it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_jsonl(path: Path) -> list:
    """Read a JSON Lines file; missing file -> []; skip partial/bad lines."""
    if not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


class FixtureGateway:
    """A spawned fixture-mode gateway process with durable temp state."""

    def __init__(
        self,
        repo_root: Path,
        tmp_path: Path,
        fixture_dict: dict,
        env_overrides: Optional[dict] = None,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.tmp_path = Path(tmp_path)
        self.fixture_dict = fixture_dict
        self.env_overrides = dict(env_overrides or {})
        self.fixture_path = self.tmp_path / "fixture.json"
        self.state_dir = self.tmp_path / "state"
        self.barriers_dir = self.state_dir / "barriers"
        self.effects_path = self.tmp_path / "effects.jsonl"
        self.requests_path = self.state_dir / "requests.jsonl"
        self.log_path = self.tmp_path / "gateway.log"
        self.port = free_port()
        self.bearer = secrets.token_hex(12)
        self.base_url = f"https://127.0.0.1:{self.port}"
        self.process: Optional[subprocess.Popen] = None
        self._log_fh = None

    # -- lifecycle ----------------------------------------------------------

    def _env(self) -> dict:
        env = dict(os.environ)
        gateway_dir = self.repo_root / "gateway"
        existing_pp = env.get("PYTHONPATH")
        env["PYTHONPATH"] = (
            str(gateway_dir)
            if not existing_pp
            else os.pathsep.join([str(gateway_dir), existing_pp])
        )
        env.update(
            {
                "HORIZON_GATEWAY_BEARER": self.bearer,
                "HORIZON_GATEWAY_PORT": str(self.port),
                "HORIZON_GATEWAY_CERT": str(self.repo_root / CERT_REL),
                "HORIZON_GATEWAY_KEY": str(self.repo_root / KEY_REL),
                "HORIZON_GATEWAY_STATE_DIR": str(self.state_dir),
                "HORIZON_AGENT_FIXTURE": str(self.fixture_path),
                "HORIZON_AGENT_EFFECTS": str(self.effects_path),
            }
        )
        for key, value in self.env_overrides.items():
            env[str(key)] = str(value)
        return env

    def start(self) -> "FixtureGateway":
        if self.process is not None and self.process.poll() is None:
            return self
        self.tmp_path.mkdir(parents=True, exist_ok=True)
        self.barriers_dir.mkdir(parents=True, exist_ok=True)
        self.fixture_path.write_text(
            json.dumps(self.fixture_dict, indent=2), encoding="utf-8"
        )
        cert = self.repo_root / CERT_REL
        key = self.repo_root / KEY_REL
        for path in (cert, key):
            if not path.is_file():
                raise HarnessError(
                    f"gateway TLS material missing: {path}. Generate it with "
                    "bash scripts/gen-dev-cert.sh"
                )
        argv = [
            sys.executable,
            "-m",
            "uvicorn",
            "horizon_gateway.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--ssl-certfile",
            str(cert),
            "--ssl-keyfile",
            str(key),
        ]
        self._log_fh = self.log_path.open("a", encoding="utf-8")
        self.process = subprocess.Popen(
            argv,
            cwd=str(self.repo_root / "gateway"),
            env=self._env(),
            stdout=self._log_fh,
            stderr=subprocess.STDOUT,
        )
        return self

    def stop(self) -> None:
        proc = self.process
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        self.process = None
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None

    def restart(self) -> None:
        self.stop()
        self.start()
        self.wait_ready(timeout=30)

    def log_tail(self, limit: int = 2000) -> str:
        if not self.log_path.is_file():
            return "<no gateway log>"
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-limit:]
        except OSError:
            return "<gateway log unreadable>"

    def wait_ready(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        last_err = "no attempt"
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                raise HarnessError(
                    f"gateway process exited early (rc={self.process.returncode}); "
                    f"log tail:\n{self.log_tail()}"
                )
            try:
                resp = httpx.get(
                    self.base_url + "/healthz", verify=False, timeout=2.0
                )
                if 200 <= resp.status_code < 300:
                    return
                last_err = f"status {resp.status_code}"
            except Exception as exc:  # noqa: BLE001 - readiness probe
                last_err = repr(exc)
            time.sleep(0.2)
        raise HarnessError(
            f"gateway at {self.base_url} did not become ready within "
            f"{timeout:.0f}s ({last_err}); log tail:\n{self.log_tail()}"
        )

    # -- barriers -----------------------------------------------------------

    def barrier_paths(self, name: str) -> tuple:
        base = self.barriers_dir / name
        return (
            base.with_name(f"{name}.reached"),
            base.with_name(f"{name}.release"),
        )

    def wait_barrier(self, name: str, timeout: float = 30.0) -> None:
        reached, _release = self.barrier_paths(name)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if reached.exists():
                return
            if self.process is not None and self.process.poll() is not None:
                raise HarnessError(
                    f"gateway exited (rc={self.process.returncode}) while waiting "
                    f"for barrier {name!r}; log tail:\n{self.log_tail()}"
                )
            time.sleep(0.05)
        raise HarnessError(
            f"timed out after {timeout:.0f}s waiting for barrier {name!r} "
            f"(expected {reached}); barrier dir contents: "
            f"{sorted(p.name for p in self.barriers_dir.glob('*'))}"
        )

    def release_barrier(self, name: str) -> None:
        self.barriers_dir.mkdir(parents=True, exist_ok=True)
        _reached, release = self.barrier_paths(name)
        release.write_text("", encoding="utf-8")

    # -- effect / request logs ---------------------------------------------

    def effects(self) -> list:
        return _read_jsonl(self.effects_path)

    def requests(self) -> list:
        return _read_jsonl(self.requests_path)

    def wait_for(
        self,
        predicate: Callable[[], bool],
        timeout: float = 10.0,
        interval: float = 0.2,
        description: str = "condition",
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(interval)
        raise HarnessError(f"timed out after {timeout:.0f}s waiting for {description}")

    # -- HTTPS client helpers ----------------------------------------------

    def client(self) -> httpx.Client:
        return httpx.Client(
            verify=False,
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.bearer}"},
            timeout=15.0,
        )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def post_message(
        self,
        cid: str,
        text: str,
        client_msg_id: Optional[str] = None,
        queued_at: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[dict] = None,
    ) -> httpx.Response:
        msg_id = client_msg_id or secrets.token_hex(8)
        idem = idempotency_key if idempotency_key is not None else msg_id
        body = {
            "clientMsgId": msg_id,
            "text": text,
            "queuedAt": queued_at or self._now_iso(),
        }
        req_headers = {"Idempotency-Key": idem}
        if headers:
            req_headers.update(headers)
        with self.client() as client:
            return client.post(
                f"/v1/conversations/{cid}/messages", json=body, headers=req_headers
            )

    def snapshot(self, cid: str) -> httpx.Response:
        with self.client() as client:
            return client.get(f"/v1/conversations/{cid}")

    def list_conversations(self) -> httpx.Response:
        with self.client() as client:
            return client.get("/v1/conversations")

    def post_prompt_response(
        self,
        cid: str,
        pid: str,
        body: dict,
        idem_key: Optional[str] = None,
        headers: Optional[dict] = None,
    ) -> httpx.Response:
        body_msg = body.get("clientMsgId") if isinstance(body, dict) else None
        key = idem_key if idem_key is not None else body_msg or secrets.token_hex(8)
        req_headers = {"Idempotency-Key": key}
        if headers:
            req_headers.update(headers)
        with self.client() as client:
            return client.post(
                f"/v1/conversations/{cid}/prompts/{pid}/responses",
                json=body,
                headers=req_headers,
            )


def make_gateway(
    repo_root: Path,
    tmp_path: Path,
    fixture_dict: dict,
    env_overrides: Optional[dict] = None,
) -> FixtureGateway:
    """Validate prerequisites, spawn a fixture gateway and wait for /healthz."""
    repo_root = Path(repo_root)
    tmp_path = Path(tmp_path)
    gateway_dir = repo_root / "gateway"
    if not gateway_dir.is_dir():
        raise HarnessError(
            f"{gateway_dir} is missing; the gateway app horizon_gateway.main:app "
            "must exist before Batch B003 tests can run."
        )
    for rel in (CERT_REL, KEY_REL):
        path = repo_root / rel
        if not path.is_file():
            raise HarnessError(
                f"gateway TLS material missing: {path}. Generate it with "
                "bash scripts/gen-dev-cert.sh"
            )
    check = run_cmd(
        [sys.executable, "-c", "import fastapi, uvicorn, httpx"],
        timeout=60,
    )
    if check.returncode != 0:
        raise HarnessError(
            "fastapi/uvicorn/httpx are not importable under "
            f"{sys.executable}; install deps with: {sys.executable} -m pip "
            "install -r gateway/requirements.txt httpx"
        )
    tmp_path.mkdir(parents=True, exist_ok=True)
    gateway = FixtureGateway(repo_root, tmp_path, fixture_dict, env_overrides)
    try:
        gateway.start()
        gateway.wait_ready(timeout=30)
    except Exception:
        gateway.stop()
        raise
    return gateway


def _parse_sse_block(block: str) -> dict:
    """Parse one SSE block (already split on blank lines)."""
    comments = []
    event_id = None
    data_parts = []
    for raw_line in block.replace("\r\n", "\n").split("\n"):
        if raw_line.startswith(":"):
            comments.append(raw_line[1:])
        elif raw_line.startswith("id:"):
            event_id = raw_line[3:].strip()
        elif raw_line.startswith("data:"):
            value = raw_line[5:]
            if value.startswith(" "):
                value = value[1:]
            data_parts.append(value)
    data_text = "\n".join(data_parts)
    try:
        data = json.loads(data_text) if data_text else None
    except json.JSONDecodeError:
        data = data_text
    return {
        "id": event_id,
        "data": data,
        "comments": comments,
        "raw": block,
    }


def collect_sse(
    gateway: FixtureGateway,
    cid: str,
    after: Optional[str] = None,
    stop_types: Optional[set] = None,
    timeout: float = 5.0,
    max_records: int = 500,
) -> list:
    """Open the event stream and collect parsed SSE records.

    Uses httpx streaming (decodes HTTP chunked framing). Stops when a record
    type in ``stop_types`` arrives, EOF, or ``timeout`` elapses. Raises
    HarnessError on a non-200 response.
    """
    path = f"/v1/conversations/{cid}/events"
    if after is not None:
        path += "?after=" + quote(str(after), safe="")
    records = []
    req_timeout = httpx.Timeout(timeout, read=timeout)
    with gateway.client() as client:
        with client.stream(
            "GET",
            path,
            headers={"Accept": "text/event-stream"},
            timeout=req_timeout,
        ) as resp:
            if resp.status_code != 200:
                body = resp.read().decode("utf-8", errors="replace")
                raise HarnessError(
                    f"SSE GET {path} returned HTTP {resp.status_code}: {body[:800]}"
                )
            cur_lines = []
            deadline = time.monotonic() + timeout
            for line in resp.iter_lines():
                if line == "":
                    if cur_lines:
                        rec = _parse_sse_block("\n".join(cur_lines))
                        records.append(rec)
                        cur_lines = []
                        data = rec.get("data")
                        if (
                            stop_types
                            and isinstance(data, dict)
                            and data.get("type") in stop_types
                        ):
                            return records
                        if len(records) >= max_records:
                            break
                else:
                    cur_lines.append(line)
                if time.monotonic() > deadline:
                    break
    if stop_types:
        raise HarnessError(
            f"SSE stream did not deliver any of {sorted(stop_types)} within "
            f"{timeout:.0f}s; got types: "
            f"{[r['data'].get('type') for r in records if isinstance(r.get('data'), dict)]}"
        )
    return records
