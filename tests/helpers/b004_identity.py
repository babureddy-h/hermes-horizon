"""Identity / panel / gateway harness for Batch B004 (F03 Access Control).

Spawns the real ``horizon_gateway.main:app`` over loopback HTTPS and the
Mac-local People & Access panel (``python -m horizon_gateway.access_panel``)
as separate subprocesses against a fresh temp directory.  The harness never
imports ``horizon_gateway`` modules in-process, never touches the public
internet and never reads or prints real secrets: every bearer / invite /
challenge value is generated at runtime.

Every test gets its own :class:`IdentityStack`; ``stop()`` is idempotent and
terminates both processes (kill after timeout), closes open clients, and joins
background SSE reader threads.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Union
from urllib.parse import quote

import httpx

from .adb_utils import HarnessError, run_cmd
from .b003_gateway import CERT_REL, KEY_REL, free_port

__all__ = [
    "AdditionalGateway",
    "IdentityStack",
    "SseReader",
    "build_gateway_env",
    "build_panel_env",
    "free_port",
    "parse_ts",
    "clock_text",
]


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _read_jsonl(path: Path) -> list:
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


def parse_ts(value) -> float:
    """Parse an epoch-seconds number or an ISO-8601 timestamp into epoch s."""
    if isinstance(value, bool):
        raise TypeError(f"not a timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            return float(text)
        except ValueError:
            pass
        iso = text
        if iso.endswith("Z") or iso.endswith("z"):
            iso = iso[:-1] + "+00:00"
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    raise TypeError(f"unsupported timestamp value: {value!r}")


def clock_text(epoch: Union[int, float]) -> str:
    """Render an epoch-seconds value as a plain decimal clock-file number."""
    text = format(float(epoch), ".6f").rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text


def _require_status(resp: httpx.Response, expected: int, label: str) -> None:
    if resp.status_code != expected:
        body = ""
        try:
            body = resp.text[:800]
        except Exception:  # noqa: BLE001 - diagnostics only
            body = "<unreadable body>"
        raise AssertionError(
            f"{label}: expected HTTP {expected}, got {resp.status_code}: {body}"
        )


def _parse_sse_block(block: str) -> dict:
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


# ---------------------------------------------------------------------------
# Environment builders (shared with manual panel spawns in tests)
# ---------------------------------------------------------------------------


def _with_pythonpath(repo_root: Path) -> dict:
    env = dict(os.environ)
    gateway_dir = str(Path(repo_root) / "gateway")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        gateway_dir if not existing else os.pathsep.join([gateway_dir, existing])
    )
    return env


def build_gateway_env(
    repo_root: Path,
    *,
    port: int,
    state_dir: Path,
    identity_db: Path,
    fixture_path: Path,
    effects_path: Path,
    legacy_bearer: str,
    clock_file: Path,
    overrides: Optional[dict] = None,
) -> dict:
    env = _with_pythonpath(Path(repo_root))
    env.update(
        {
            "HORIZON_GATEWAY_PORT": str(port),
            "HORIZON_GATEWAY_CERT": str(Path(repo_root) / CERT_REL),
            "HORIZON_GATEWAY_KEY": str(Path(repo_root) / KEY_REL),
            "HORIZON_GATEWAY_STATE_DIR": str(state_dir),
            "HORIZON_IDENTITY_DB": str(identity_db),
            "HORIZON_AGENT_FIXTURE": str(fixture_path),
            "HORIZON_AGENT_EFFECTS": str(effects_path),
            "HORIZON_GATEWAY_BEARER": legacy_bearer,
            "HORIZON_TEST_HOOKS": "1",
            "HORIZON_TEST_CLOCK_FILE": str(clock_file),
            "HORIZON_PAIRING_CHALLENGE_TTL_SECONDS": "300",
        }
    )
    for key, value in (overrides or {}).items():
        if value is not None:
            env[str(key)] = str(value)
    return env


def build_panel_env(
    repo_root: Path,
    *,
    state_dir: Path,
    identity_db: Path,
    clock_file: Path,
    overrides: Optional[dict] = None,
) -> dict:
    env = _with_pythonpath(Path(repo_root))
    env.update(
        {
            "HORIZON_GATEWAY_STATE_DIR": str(state_dir),
            "HORIZON_IDENTITY_DB": str(identity_db),
            "HORIZON_TEST_HOOKS": "1",
            "HORIZON_TEST_CLOCK_FILE": str(clock_file),
            "HORIZON_PAIRING_CHALLENGE_TTL_SECONDS": "300",
        }
    )
    for key, value in (overrides or {}).items():
        if value is not None:
            env[str(key)] = str(value)
    return env


# ---------------------------------------------------------------------------
# SSE reader (background thread with EOF / status reporting)
# ---------------------------------------------------------------------------


class SseReader:
    """Reads ``/v1/conversations/{cid}/events`` in a daemon thread.

    Records ``status_code`` and ``body_text`` for non-200 responses, and sets
    ``closed`` (with ``closed_at``) when the server closes the stream.
    """

    def __init__(
        self,
        base_url: str,
        cid: str,
        token: Optional[str],
        after: Optional[str] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.cid = cid
        self.token = token
        self.after = after
        self.status_code: Optional[int] = None
        self.body_text = ""
        self.error: Optional[str] = None
        self.closed_at: Optional[float] = None
        self.opened_at: Optional[float] = None
        self._records: list = []
        self._lock = threading.Lock()
        self._opened = threading.Event()
        self._closed = threading.Event()
        self._stop = threading.Event()
        self._client: Optional[httpx.Client] = None
        self._resp = None
        self._thread: Optional[threading.Thread] = None

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> "SseReader":
        self._thread = threading.Thread(
            target=self._run,
            name=f"b004-sse-{self.cid[:12]}",
            daemon=True,
        )
        self._thread.start()
        return self

    def _path(self) -> str:
        path = f"/v1/conversations/{self.cid}/events"
        if self.after is not None:
            path += "?after=" + quote(str(self.after), safe="")
        return path

    def _run(self) -> None:
        headers = {"Accept": "text/event-stream"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        timeout = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)
        try:
            self._client = httpx.Client(
                verify=False,
                trust_env=False,
                base_url=self.base_url,
                timeout=timeout,
                headers=headers,
            )
            with self._client.stream("GET", self._path()) as resp:
                self._resp = resp
                self.status_code = resp.status_code
                if resp.status_code != 200:
                    try:
                        raw = resp.read()
                    except Exception:  # noqa: BLE001
                        raw = b""
                    self.body_text = raw.decode("utf-8", errors="replace")
                    self._opened.set()
                    return
                self.opened_at = time.monotonic()
                self._opened.set()
                cur_lines: list = []
                for line in resp.iter_lines():
                    if self._stop.is_set():
                        break
                    if line == "":
                        if cur_lines:
                            rec = _parse_sse_block("\n".join(cur_lines))
                            with self._lock:
                                self._records.append(rec)
                            cur_lines = []
                    else:
                        cur_lines.append(line)
        except Exception as exc:  # noqa: BLE001 - stream teardown races
            if not self._stop.is_set():
                self.error = repr(exc)
            self._opened.set()
        finally:
            self.closed_at = time.monotonic()
            self._closed.set()
            if not self._opened.is_set():
                self._opened.set()
            try:
                if self._client is not None:
                    self._client.close()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        self._stop.set()
        resp = self._resp
        if resp is not None:
            try:
                resp.close()
            except Exception:  # noqa: BLE001
                pass
        client = self._client
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    # -- observations -------------------------------------------------------

    def wait_opened(self, timeout: float = 5.0) -> Optional[int]:
        if not self._opened.wait(timeout):
            raise HarnessError(
                f"SSE stream for {self.cid!r} did not open within {timeout:.1f}s "
                f"(status={self.status_code}, error={self.error})"
            )
        return self.status_code

    def wait_closed(self, timeout: float = 5.0) -> bool:
        return self._closed.wait(timeout)

    def is_closed(self) -> bool:
        return self._closed.is_set()

    def is_opened(self) -> bool:
        return self._opened.is_set()

    def records(self) -> list:
        with self._lock:
            return list(self._records)

    def wait_for_record(
        self,
        predicate: Callable[[dict], bool],
        timeout: float = 5.0,
    ) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for rec in self.records():
                try:
                    if predicate(rec):
                        return rec
                except Exception:  # noqa: BLE001
                    continue
            time.sleep(0.05)
        raise HarnessError(
            f"timed out waiting for matching SSE record on {self.cid!r}; "
            f"got {len(self.records())} records, closed={self.is_closed()}, "
            f"status={self.status_code}"
        )


# ---------------------------------------------------------------------------
# Extra gateway sharing an existing IdentityStack state (remote-client tests)
# ---------------------------------------------------------------------------


class AdditionalGateway:
    """A second gateway process on the same state dir / identity DB.

    Used by S22 to simulate a remote client peer (``HORIZON_TEST_CLIENT_ADDR``)
    while the primary stack stays loopback for panel/challenge operations.
    """

    def __init__(
        self,
        stack: "IdentityStack",
        port: int,
        proc: subprocess.Popen,
        log_path: Path,
        log_fh,
    ) -> None:
        self.stack = stack
        self.port = port
        self.base_url = f"https://127.0.0.1:{port}"
        self.log_path = log_path
        self._proc = proc
        self._log_fh = log_fh

    def log_text(self) -> str:
        if not self.log_path.is_file():
            return ""
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def log_tail(self, limit: int = 2000) -> str:
        text = self.log_text()
        return text[-limit:] if text else "<no gateway log>"

    def stop(self) -> None:
        IdentityStack._stop_process(self._proc)
        IdentityStack._close_fh(self._log_fh)
        self._log_fh = None

    def client(self, token: Optional[str] = None) -> httpx.Client:
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        return httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            headers=headers,
            timeout=15.0,
        )

    def request(
        self,
        method: str,
        path: str,
        token: Optional[str] = None,
        **kwargs,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if token is not None:
            headers.setdefault("Authorization", f"Bearer {token}")
        with httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            timeout=15.0,
            headers=headers,
        ) as client:
            return client.request(method, path, **kwargs)

    def gateway_request(
        self,
        method: str,
        path: str,
        token: Optional[str] = None,
        **kwargs,
    ) -> httpx.Response:
        return self.request(method, path, token=token, **kwargs)

    def pair_owner_physical(
        self,
        challenge: dict,
        device_name: str,
        device_id: Optional[str] = None,
    ) -> httpx.Response:
        body = {
            "challengeId": challenge.get("challengeId"),
            "code": challenge.get("code"),
            "deviceName": device_name,
        }
        if device_id is not None:
            body["deviceId"] = device_id
        return self.request("POST", "/v1/pairing/owner-physical", json=body)


# ---------------------------------------------------------------------------
# IdentityStack
# ---------------------------------------------------------------------------


class IdentityStack:
    """A spawned gateway + panel pair sharing one fresh temp state dir."""

    def __init__(
        self,
        repo_root: Path,
        base_tmp: Path,
        fixture_dict: Optional[dict] = None,
        env_overrides: Optional[dict] = None,
    ) -> None:
        self.repo_root = Path(repo_root)
        base_tmp = Path(base_tmp)
        base_tmp.mkdir(parents=True, exist_ok=True)
        self.work_dir = Path(
            tempfile.mkdtemp(prefix="b004_", dir=str(base_tmp))
        )
        self.state_dir = self.work_dir / "state"
        self.barriers_dir = self.state_dir / "barriers"
        self.identity_db_path = self.state_dir / "identity.db"
        self.clock_path = self.work_dir / "clock.txt"
        self.effects_path = self.work_dir / "effects.jsonl"
        self.requests_path = self.state_dir / "requests.jsonl"
        self.fixture_path = self.work_dir / "fixture.json"
        self.gateway_log_path = self.work_dir / "gateway.log"
        self.panel_log_path = self.work_dir / "panel.log"
        self.fixture_dict = (
            dict(fixture_dict)
            if fixture_dict is not None
            else {"version": 1, "conversations": [], "turns": [], "prompts": {}}
        )
        self.env_overrides = dict(env_overrides or {})
        self.port = free_port()
        self.panel_port = free_port()
        self.base_url = f"https://127.0.0.1:{self.port}"
        self.panel_url = f"http://127.0.0.1:{self.panel_port}"
        self.legacy_bearer = secrets.token_hex(16)
        self._gateway_proc: Optional[subprocess.Popen] = None
        self._panel_proc: Optional[subprocess.Popen] = None
        self._children: list = []
        self._gateway_log_fh = None
        self._panel_log_fh = None
        self._readers: list = []
        self._clients: list = []
        self._current_clock: float = float(int(time.time()))
        self._started = False

    # -- lifecycle ----------------------------------------------------------

    def _check_prerequisites(self) -> None:
        gateway_dir = self.repo_root / "gateway"
        if not gateway_dir.is_dir():
            raise HarnessError(
                f"{gateway_dir} is missing; the gateway app "
                "horizon_gateway.main:app must exist before Batch B004 tests "
                "can run."
            )
        for rel in (CERT_REL, KEY_REL):
            path = self.repo_root / rel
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

    def start(self) -> "IdentityStack":
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.barriers_dir.mkdir(parents=True, exist_ok=True)
        self.fixture_path.write_text(
            json.dumps(self.fixture_dict, indent=2), encoding="utf-8"
        )
        self.set_clock(int(time.time()))
        self._check_prerequisites()
        self._start_gateway()
        try:
            self._start_panel()
        except Exception:
            self._stop_gateway_process()
            raise
        self._started = True
        return self

    def _gateway_env(self) -> dict:
        return build_gateway_env(
            self.repo_root,
            port=self.port,
            state_dir=self.state_dir,
            identity_db=self.identity_db_path,
            fixture_path=self.fixture_path,
            effects_path=self.effects_path,
            legacy_bearer=self.legacy_bearer,
            clock_file=self.clock_path,
            overrides=self.env_overrides,
        )

    def panel_env(self, overrides: Optional[dict] = None) -> dict:
        merged = dict(self.env_overrides)
        merged.update(overrides or {})
        return build_panel_env(
            self.repo_root,
            state_dir=self.state_dir,
            identity_db=self.identity_db_path,
            clock_file=self.clock_path,
            overrides=merged,
        )

    def _start_gateway(self) -> None:
        cert = self.repo_root / CERT_REL
        key = self.repo_root / KEY_REL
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
        self._gateway_log_fh = self.gateway_log_path.open("a", encoding="utf-8")
        self._gateway_proc = subprocess.Popen(
            argv,
            cwd=str(self.repo_root / "gateway"),
            env=self._gateway_env(),
            stdout=self._gateway_log_fh,
            stderr=subprocess.STDOUT,
        )
        self._wait_gateway_ready(timeout=30.0)

    def _wait_gateway_ready(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        last_err = "no attempt"
        while time.monotonic() < deadline:
            if self._gateway_proc is not None and self._gateway_proc.poll() is not None:
                raise HarnessError(
                    "gateway process exited early "
                    f"(rc={self._gateway_proc.returncode}); log tail:\n"
                    f"{self.log_tail()}"
                )
            try:
                resp = httpx.get(
                    self.base_url + "/healthz",
                    verify=False,
                    trust_env=False,
                    timeout=2.0,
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

    def _start_panel(self) -> None:
        argv = [
            sys.executable,
            "-m",
            "horizon_gateway.access_panel",
            "--port",
            str(self.panel_port),
        ]
        self._panel_log_fh = self.panel_log_path.open("a", encoding="utf-8")
        self._panel_proc = subprocess.Popen(
            argv,
            cwd=str(self.repo_root / "gateway"),
            env=self.panel_env(),
            stdout=self._panel_log_fh,
            stderr=subprocess.STDOUT,
        )
        self._wait_panel_ready(timeout=30.0)

    def _wait_panel_ready(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        last_err = "no attempt"
        while time.monotonic() < deadline:
            if self._panel_proc is not None and self._panel_proc.poll() is not None:
                raise HarnessError(
                    "access panel process exited early "
                    f"(rc={self._panel_proc.returncode}); log tail:\n"
                    f"{self.panel_log_tail()}"
                )
            try:
                resp = httpx.get(
                    self.panel_url + "/panel/api/state",
                    trust_env=False,
                    timeout=2.0,
                )
                if resp.status_code in (200, 403):
                    return
                last_err = f"status {resp.status_code}"
            except Exception as exc:  # noqa: BLE001 - readiness probe
                last_err = repr(exc)
            time.sleep(0.2)
        raise HarnessError(
            f"access panel at {self.panel_url} did not become ready within "
            f"{timeout:.0f}s ({last_err}); log tail:\n{self.panel_log_tail()}"
        )

    @staticmethod
    def _stop_process(proc: Optional[subprocess.Popen]) -> None:
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    @staticmethod
    def _close_fh(fh) -> None:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass

    def _stop_gateway_process(self) -> None:
        self._stop_process(self._gateway_proc)
        self._gateway_proc = None
        self._close_fh(self._gateway_log_fh)
        self._gateway_log_fh = None

    def _stop_panel_process(self) -> None:
        self._stop_process(self._panel_proc)
        self._panel_proc = None
        self._close_fh(self._panel_log_fh)
        self._panel_log_fh = None

    def stop(self) -> None:
        """Terminate processes, close clients/threads; safe to call twice."""
        for reader in list(self._readers):
            try:
                reader.close()
            except Exception:  # noqa: BLE001
                pass
        self._readers.clear()
        for client in list(self._clients):
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        self._clients.clear()
        for child in list(self._children):
            try:
                child.stop()
            except Exception:  # noqa: BLE001
                pass
        self._children.clear()
        self._stop_panel_process()
        self._stop_gateway_process()
        self._started = False

    def restart_gateway(self) -> "IdentityStack":
        self._stop_gateway_process()
        self._start_gateway()
        return self

    def spawn_shared_gateway(
        self, env_overrides: Optional[dict] = None
    ) -> AdditionalGateway:
        """Start an extra gateway on the same state dir / identity DB.

        ``env_overrides`` is merged over the stack's own gateway overrides
        (e.g. ``{"HORIZON_TEST_CLIENT_ADDR": "203.0.113.7"}``).  The child is
        tracked and stopped by :meth:`stop`.
        """
        port = free_port()
        overrides = dict(self.env_overrides)
        overrides.update(env_overrides or {})
        env = build_gateway_env(
            self.repo_root,
            port=port,
            state_dir=self.state_dir,
            identity_db=self.identity_db_path,
            fixture_path=self.fixture_path,
            effects_path=self.effects_path,
            legacy_bearer=self.legacy_bearer,
            clock_file=self.clock_path,
            overrides=overrides,
        )
        cert = self.repo_root / CERT_REL
        key = self.repo_root / KEY_REL
        log_path = self.work_dir / f"gateway_{port}.log"
        log_fh = log_path.open("a", encoding="utf-8")
        argv = [
            sys.executable,
            "-m",
            "uvicorn",
            "horizon_gateway.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ssl-certfile",
            str(cert),
            "--ssl-keyfile",
            str(key),
        ]
        proc = subprocess.Popen(
            argv,
            cwd=str(self.repo_root / "gateway"),
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
        )
        handle = AdditionalGateway(self, port, proc, log_path, log_fh)
        self._children.append(handle)
        deadline = time.monotonic() + 30.0
        last_err = "no attempt"
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                handle.stop()
                if handle in self._children:
                    self._children.remove(handle)
                raise HarnessError(
                    "shared gateway process exited early "
                    f"(rc={proc.returncode}); log tail:\n{handle.log_tail()}"
                )
            try:
                resp = httpx.get(
                    handle.base_url + "/healthz",
                    verify=False,
                    trust_env=False,
                    timeout=2.0,
                )
                if 200 <= resp.status_code < 300:
                    return handle
                last_err = f"status {resp.status_code}"
            except Exception as exc:  # noqa: BLE001 - readiness probe
                last_err = repr(exc)
            time.sleep(0.2)
        handle.stop()
        if handle in self._children:
            self._children.remove(handle)
        raise HarnessError(
            f"shared gateway at {handle.base_url} did not become ready within "
            f"30s ({last_err}); log tail:\n{handle.log_tail()}"
        )

    # -- clock --------------------------------------------------------------

    def now(self) -> float:
        return float(time.time())

    def set_clock(self, epoch: Union[int, float]) -> None:
        self.work_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.clock_path.with_name("clock.txt.tmp")
        text = clock_text(epoch)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.clock_path)
        self._current_clock = float(text)

    # -- HTTP clients -------------------------------------------------------

    def client(self, token: Optional[str]) -> httpx.Client:
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        client = httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            headers=headers,
            timeout=15.0,
        )
        self._clients.append(client)
        return client

    def panel_client(self, token: Optional[str] = None) -> httpx.Client:
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        client = httpx.Client(
            trust_env=False,
            base_url=self.panel_url,
            headers=headers,
            timeout=15.0,
        )
        self._clients.append(client)
        return client

    def _gateway_request(
        self, token: Optional[str], method: str, path: str, **kwargs
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if token is not None:
            headers.setdefault("Authorization", f"Bearer {token}")
        with httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            timeout=15.0,
            headers=headers,
        ) as client:
            return client.request(method, path, **kwargs)

    def gateway_request(
        self,
        method: str,
        path: str,
        token: Optional[str] = None,
        **kwargs,
    ) -> httpx.Response:
        """Public unauthenticated-or-token gateway request helper."""
        return self._gateway_request(token, method, path, **kwargs)

    def _panel_request(
        self, method: str, path: str, token: Optional[str] = None, **kwargs
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if token is not None:
            headers.setdefault("Authorization", f"Bearer {token}")
        with httpx.Client(
            trust_env=False,
            base_url=self.panel_url,
            timeout=15.0,
            headers=headers,
        ) as client:
            return client.request(method, path, **kwargs)

    def panel_state(self) -> dict:
        resp = self._panel_request("GET", "/panel/api/state")
        _require_status(resp, 200, "GET /panel/api/state")
        body = resp.json()
        if not isinstance(body, dict):
            raise AssertionError(f"GET /panel/api/state returned non-object: {body!r}")
        return body

    def panel_html(self) -> str:
        resp = self._panel_request("GET", "/panel/")
        _require_status(resp, 200, "GET /panel/")
        return resp.text

    def audit_entries(self) -> list:
        resp = self._panel_request("GET", "/panel/api/audit")
        _require_status(resp, 200, "GET /panel/api/audit")
        body = resp.json()
        entries = body.get("entries") if isinstance(body, dict) else None
        if not isinstance(entries, list):
            raise AssertionError(
                f"GET /panel/api/audit missing entries list: {body!r}"
            )
        return entries

    # -- identity helpers ---------------------------------------------------

    def issue_challenge(self) -> dict:
        resp = self._panel_request(
            "POST", "/panel/api/owner-pairing/challenge", json={}
        )
        _require_status(resp, 201, "POST /panel/api/owner-pairing/challenge")
        body = resp.json()
        if not isinstance(body, dict):
            raise AssertionError(
                f"owner pairing challenge returned non-object: {body!r}"
            )
        return body

    def pair_owner_physical(
        self,
        challenge: dict,
        device_name: str,
        device_id: Optional[str] = None,
    ) -> httpx.Response:
        body = {
            "challengeId": challenge.get("challengeId"),
            "code": challenge.get("code"),
            "deviceName": device_name,
        }
        if device_id is not None:
            body["deviceId"] = device_id
        with httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            timeout=15.0,
        ) as client:
            return client.post("/v1/pairing/owner-physical", json=body)

    def pair_owner(self, device_name: str = "Owner phone") -> dict:
        challenge = self.issue_challenge()
        resp = self.pair_owner_physical(challenge, device_name)
        _require_status(resp, 201, "POST /v1/pairing/owner-physical")
        body = resp.json()
        if not isinstance(body, dict):
            raise AssertionError(
                f"owner pairing returned non-object: {body!r}"
            )
        return body

    def issue_invite(
        self, person_label: str, device_name: Optional[str] = None
    ) -> dict:
        body = {"personLabel": person_label}
        if device_name is not None:
            body["deviceName"] = device_name
        resp = self._panel_request("POST", "/panel/api/invites", json=body)
        _require_status(resp, 201, "POST /panel/api/invites")
        data = resp.json()
        if not isinstance(data, dict):
            raise AssertionError(f"invite issuance returned non-object: {data!r}")
        return data

    def redeem(
        self,
        code: str,
        device_name: str,
        device_id: Optional[str] = None,
    ) -> httpx.Response:
        body = {"code": code, "deviceName": device_name}
        if device_id is not None:
            body["deviceId"] = device_id
        with httpx.Client(
            verify=False,
            trust_env=False,
            base_url=self.base_url,
            timeout=15.0,
        ) as client:
            return client.post("/v1/invites/redeem", json=body)

    def revoke_device(self, device_id: str) -> httpx.Response:
        return self._panel_request(
            "POST", f"/panel/api/devices/{device_id}/revoke"
        )

    def revoke_person(self, person_id: str) -> httpx.Response:
        return self._panel_request(
            "POST", f"/panel/api/persons/{person_id}/revoke"
        )

    def revoke_invite(self, invite_id: str) -> httpx.Response:
        return self._panel_request(
            "POST", f"/panel/api/invites/{invite_id}/revoke"
        )

    def kill_switch_host(self) -> httpx.Response:
        return self._panel_request("POST", "/panel/api/kill-switch")

    def kill_switch_owner(self, token: str) -> httpx.Response:
        return self._gateway_request(token, "POST", "/v1/admin/kill-switch")

    # -- observation --------------------------------------------------------

    def effects(self) -> list:
        return _read_jsonl(self.effects_path)

    def requests(self) -> list:
        return _read_jsonl(self.requests_path)

    def gateway_log_text(self) -> str:
        if not self.gateway_log_path.is_file():
            return ""
        try:
            return self.gateway_log_path.read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return ""

    def panel_log_text(self) -> str:
        if not self.panel_log_path.is_file():
            return ""
        try:
            return self.panel_log_path.read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return ""

    def log_tail(self, limit: int = 2000) -> str:
        if not self.gateway_log_path.is_file():
            return "<no gateway log>"
        text = self.gateway_log_text()
        return text[-limit:] if text else "<no gateway log>"

    def panel_log_tail(self, limit: int = 2000) -> str:
        if not self.panel_log_path.is_file():
            return "<no panel log>"
        text = self.panel_log_text()
        return text[-limit:] if text else "<no panel log>"

    def identity_db_bytes(self) -> bytes:
        chunks = []
        for suffix in ("", "-wal", "-shm", "-journal"):
            path = Path(str(self.identity_db_path) + suffix)
            if path.is_file():
                try:
                    chunks.append(path.read_bytes())
                except OSError:
                    pass
        return b"".join(chunks)

    def scan_for_plaintext(self, needle: Union[str, bytes]) -> list:
        """Return every file path under the stack tree containing ``needle``.

        Scans the state dir (including identity/chat SQLite files and
        ``requests.jsonl``), the effects log, and the gateway/panel logs.
        """
        if isinstance(needle, str):
            needle = needle.encode("utf-8")
        if not needle:
            return []
        roots = []
        if self.work_dir.exists():
            roots.append(self.work_dir)
        for extra in (
            self.state_dir,
            self.effects_path,
            self.gateway_log_path,
            self.panel_log_path,
        ):
            if extra.exists() and not str(extra).startswith(str(self.work_dir)):
                roots.append(extra)
        leaks = []
        seen = set()
        for root in roots:
            if root.is_file():
                paths = [root]
            elif root.is_dir():
                paths = sorted(p for p in root.rglob("*") if p.is_file())
            else:
                paths = []
            for path in paths:
                key = str(path)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                if needle in data:
                    leaks.append(key)
        return leaks

    # -- SSE helpers --------------------------------------------------------

    def open_sse(
        self,
        cid: str,
        token: Optional[str],
        after: Optional[str] = None,
    ) -> SseReader:
        reader = SseReader(self.base_url, cid, token, after=after).start()
        self._readers.append(reader)
        return reader

    def sse(
        self,
        cid: str,
        token: Optional[str],
        timeout: float = 3.0,
        stop_types: Optional[set] = None,
        after: Optional[str] = None,
    ) -> list:
        reader = self.open_sse(cid, token, after=after)
        try:
            status = reader.wait_opened(timeout=timeout)
            if status != 200:
                raise HarnessError(
                    f"SSE GET /v1/conversations/{cid}/events returned HTTP "
                    f"{status}: {reader.body_text[:800]}"
                )
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                recs = reader.records()
                if stop_types:
                    for rec in recs:
                        data = rec.get("data")
                        if (
                            isinstance(data, dict)
                            and data.get("type") in stop_types
                        ):
                            return recs
                if reader.is_closed():
                    break
                time.sleep(0.05)
            recs = reader.records()
            if stop_types:
                types = [
                    rec.get("data", {}).get("type")
                    if isinstance(rec.get("data"), dict)
                    else None
                    for rec in recs
                ]
                raise HarnessError(
                    f"SSE stream did not deliver any of {sorted(stop_types)} "
                    f"within {timeout:.1f}s; got types: {types}"
                )
            return recs
        finally:
            reader.close()
