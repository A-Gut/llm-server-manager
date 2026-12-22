#!/usr/bin/env python3
"""Push allowed server files to a remote LLM Server Manager via POST /api/update.

Usage:
  py -3 deploy_remote.py http://192.168.178.120:8765 YOUR_TOKEN
  py -3 deploy_remote.py http://192.168.178.120:8765 YOUR_TOKEN --no-restart
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

HERE = Path(__file__).absolute().parent

DEFAULT_FILES = [
    "server.py",
    "llama_update.py",
    "relaunch_helper.py",
    "start.sh",
    "start.bat",
    "config.example.json",
    "relaunch.sh",
]


def local_server_build() -> str:
    text = (HERE / "server.py").read_text(encoding="utf-8", errors="replace")
    match = re.search(r'"server_build":\s*"([^"]+)"', text)
    return match.group(1) if match else ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy LLM Server Manager files remotely")
    parser.add_argument("base_url", help="Server base URL, e.g. http://192.168.178.120:8765")
    parser.add_argument("token", help="Shared token from the remote config.json")
    parser.add_argument(
        "--files",
        nargs="*",
        default=DEFAULT_FILES,
        help="Filenames from this folder to upload",
    )
    parser.add_argument("--no-restart", action="store_true", help="Do not restart remote server")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    expected_build = local_server_build()
    files: dict[str, str] = {}
    for name in args.files:
        path = HERE / name
        if not path.is_file():
            print(f"Skip missing file: {name}")
            continue
        text = path.read_text(encoding="utf-8")
        if name.endswith(".sh"):
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        files[name] = text
        print(f"Prepare {name} ({len(text)} chars)")

    if not files:
        print("No files to upload")
        return 1

    # Prefer shipping server.py + helpers together so preflight can import cleanly.
    if "server.py" in files and "llama_update.py" not in files and (HERE / "llama_update.py").is_file():
        files["llama_update.py"] = (HERE / "llama_update.py").read_text(encoding="utf-8")
        print("Auto-include llama_update.py")
    if "server.py" in files and "relaunch_helper.py" not in files and (HERE / "relaunch_helper.py").is_file():
        files["relaunch_helper.py"] = (HERE / "relaunch_helper.py").read_text(encoding="utf-8")
        print("Auto-include relaunch_helper.py")

    body = {"files": files, "restart": not args.no_restart}
    req = Request(
        f"{base}/api/update",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {args.token}",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            print("OK", payload)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code}: {detail}")
        if exc.code == 404:
            print(
                "Remote server does not have /api/update yet. "
                "Copy server.py manually once, restart, then rerun this script."
            )
        if exc.code == 400 and "Preflight" in detail:
            print(
                "Remote refused the update because the new code failed preflight. "
                "Previous files were kept/restored; the server should still be reachable."
            )
        return 1
    except URLError as exc:
        print(f"Connection failed: {exc}")
        return 1

    if args.no_restart:
        return 0

    print("Waiting for remote restart...")
    time.sleep(2)
    last_error = ""
    for i in range(40):
        try:
            ping = Request(
                f"{base}/api/defaults",
                headers={"Authorization": f"Bearer {args.token}"},
            )
            with urlopen(ping, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            build = data.get("server_build")
            print(f"Remote up (try {i + 1}). server_build={build}")
            if expected_build and build != expected_build:
                # Old process may still be answering briefly, or rollback restored old code.
                last_error = f"expected build {expected_build}, got {build}"
                time.sleep(0.5)
                continue
            print("Remote is up again. update_supported=", data.get("update_supported"))
            return 0
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.5)
    print("Upload succeeded, but remote did not come back healthy.")
    if last_error:
        print("Last error:", last_error)
    print("Check relaunch.log on the Mac and start.sh if needed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
