"""Local Mac-gateway stub management for the Sprint 1 contract suite (S01-T5).

The gateway is the QA-facing seam named in the story: a FastAPI/Uvicorn app
(``horizon_gateway.main:app``) served over HTTPS on 127.0.0.1:8643 with the
repo's self-signed dev certificate (``gateway/certs/dev-cert.pem`` +
``gateway/certs/dev-key.pem``), exposing ``/healthz``.

Rules honoured here:

* Nothing touches the public internet -- only loopback 127.0.0.1:8643, and TLS
  verification is disabled ONLY because the dev cert is intentionally
  self-signed. No secret material is read or printed.
* If the orchestrator already started the gateway, we detect it via /healthz
  and reuse it (an externally started process is never killed by us).
* Otherwise we spawn ``uvicorn`` from the repo ``.venv`` and tear it down at
  session end.
* Missing gateway/, certificates, uvicorn/fastapi, or an unreachable /healthz
  are hard failures (:class:`HarnessError`) naming the missing piece -- never
  skips.
"""

from __future__ import annotations

import os
import ssl
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .adb_utils import HarnessError, run_cmd

GATEWAY_HOST = "127.0.0.1"
GATEWAY_PORT = 8643
HEALTHZ_PATH = "/healthz"
CERT_REL = Path("gateway/certs/dev-cert.pem")
KEY_REL = Path("gateway/certs/dev-key.pem")


def gateway_url() -> str:
    """The /healthz URL used for readiness probing."""
    return f"https://{GATEWAY_HOST}:{GATEWAY_PORT}{HEALTHZ_PATH}"


def _unverified_ssl_context() -> ssl.SSLContext:
    """SSL context that tolerates the self-signed dev certificate."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def probe_healthz(timeout: float = 2.0) -> bool:
    """Return True when the gateway answers /healthz with a 2xx status."""
    req = urllib.request.Request(gateway_url(), method="GET")
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=_unverified_ssl_context()
        ) as resp:
            return 200 <= int(resp.status) < 300
    except Exception:
        return False


@dataclass
class GatewayHandle:
    """Result of :func:`start_gateway`; tears down only what we spawned."""

    url: str
    process: Optional[subprocess.Popen]  # None => reused external instance

    def stop(self) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)


def _tail(proc: subprocess.Popen) -> str:
    """Best-effort captured output tail of a spawned process (for messages)."""
    try:
        if proc.stdout is not None:
            data = proc.stdout.read()
            return (data or "")[-2000:]
    except Exception:
        pass
    return "<no output captured>"


def start_gateway(repo_root: Path, *, wait_timeout: float = 30.0) -> GatewayHandle:
    """Reuse or spawn the gateway stub; block until /healthz answers.

    Raises HarnessError naming the missing prerequisite when gateway/, the dev
    certs, uvicorn/fastapi, or the health endpoint cannot be brought up.
    """
    url = gateway_url()

    # Already running (e.g. started manually by the orchestrator): reuse it.
    if probe_healthz():
        return GatewayHandle(url=url, process=None)

    gateway_dir = repo_root / "gateway"
    if not gateway_dir.is_dir():
        raise HarnessError(
            f"gateway stub directory {gateway_dir} is missing; the Mac gateway "
            "stub (FastAPI horizon_gateway.main:app, HTTPS 8643) must be "
            "implemented by the build tool before S01-T5 can run."
        )

    cert = repo_root / CERT_REL
    key = repo_root / KEY_REL
    for path in (cert, key):
        if not path.is_file():
            raise HarnessError(
                f"gateway TLS material missing: {path} "
                "(self-signed dev cert + key are required for HTTPS 8643)."
            )

    venv_py = repo_root / ".venv" / "bin" / "python"
    python = str(venv_py) if venv_py.is_file() else sys.executable
    check = run_cmd([python, "-c", "import uvicorn, fastapi"], timeout=60)
    if check.returncode != 0:
        raise HarnessError(
            "uvicorn/fastapi are not importable for the gateway stub; install "
            f"the gateway deps first: {python} -m pip install fastapi uvicorn"
        )

    env = dict(os.environ)
    extra = [str(gateway_dir), str(gateway_dir / "src")]
    if env.get("PYTHONPATH"):
        extra.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(extra)

    argv = [
        python,
        "-m",
        "uvicorn",
        "horizon_gateway.main:app",
        "--host",
        GATEWAY_HOST,
        "--port",
        str(GATEWAY_PORT),
        "--ssl-certfile",
        str(cert),
        "--ssl-keyfile",
        str(key),
    ]
    proc = subprocess.Popen(
        argv,
        cwd=str(gateway_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    deadline = time.monotonic() + wait_timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise HarnessError(
                f"gateway process exited early (rc={proc.returncode}); output "
                f"tail:\n{_tail(proc)}"
            )
        if probe_healthz(timeout=2.0):
            return GatewayHandle(url=url, process=proc)
        time.sleep(0.5)

    output = _tail(proc)
    proc.terminate()
    raise HarnessError(
        f"gateway did not answer {url} within {wait_timeout:.0f}s; output tail:\n{output}"
    )