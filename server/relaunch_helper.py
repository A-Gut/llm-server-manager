#!/usr/bin/env python3
"""Safe server relaunch: start server, health-check, restore *.bak on failure."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "relaunch.log"
PY = sys.executable
CONFIG_PATH = ROOT / "config.json"


def log(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(msg.rstrip() + "\n")


def control_port() -> int:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return int(data.get("listen_port") or 8765)
    except Exception:
        return 8765


def restore_backups() -> None:
    for bak in ROOT.glob("*.bak"):
        target = bak.with_name(bak.name[:-4])  # strip ".bak"
        target.write_bytes(bak.read_bytes())
        log(f"restored {target.name} from backup")


def configured_token() -> str:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return str(data.get("token") or "").strip()
    except Exception:
        return ""


def health_ok(port: int) -> bool:
    """Return True if the server is accepting HTTP on the control port.

    Prefer unauthenticated /api/health. Fall back to /api/defaults with the
    configured bearer token. A 401 on /api/defaults still means the process is
    up — never treat auth failure as a failed relaunch (that killed Mac after
    enabling token).
    """
    from urllib.error import HTTPError, URLError
    from urllib.request import Request

    base = f"http://127.0.0.1:{port}"
    # 1) Dedicated health endpoint (no auth).
    try:
        with urlopen(f"{base}/api/health", timeout=2) as resp:
            if 200 <= resp.status < 300:
                return True
    except HTTPError as exc:
        # Unexpected, but any HTTP response means the server bound the port.
        if exc.code:
            return True
    except (URLError, OSError, TimeoutError):
        pass
    except Exception:
        pass

    # 2) Authenticated defaults (older builds without /api/health).
    headers = {}
    token = configured_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = Request(f"{base}/api/defaults", headers=headers)
        with urlopen(req, timeout=2) as resp:
            return 200 <= resp.status < 300
    except HTTPError as exc:
        # 401/403 => process is alive; only connection failures mean down.
        return exc.code in (401, 403) or (200 <= int(exc.code) < 500)
    except (URLError, OSError, TimeoutError, Exception):
        return False


def clear_port(port: int) -> None:
    if os.name == "nt":
        return
    try:
        out = subprocess.run(
            ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            check=False,
        )
        for pid in (out.stdout or "").split():
            subprocess.run(["kill", pid], check=False)
            time.sleep(0.5)
            subprocess.run(["kill", "-9", pid], check=False)
    except Exception as exc:
        log(f"port cleanup skipped: {exc}")


def start_server() -> subprocess.Popen:
    kwargs: dict = {
        "cwd": str(ROOT),
        "stdout": LOG.open("a", encoding="utf-8"),
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    return subprocess.Popen([PY, "-u", "server.py"], **kwargs)


def wait_health(port: int, timeout_sec: float = 20.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if health_ok(port):
            return True
        time.sleep(0.5)
    return False


def main() -> int:
    port = control_port()
    time.sleep(2)
    log("--- relaunch helper start ---")
    clear_port(port)
    for attempt in range(2):
        proc = start_server()
        log(f"started pid={proc.pid} attempt={attempt + 1}")
        if wait_health(port):
            log("relaunch healthy")
            return 0
        log("health check failed")
        try:
            proc.terminate()
        except Exception:
            pass
        time.sleep(1)
        if attempt == 0:
            restore_backups()
    log("relaunch gave up")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
