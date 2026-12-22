#!/usr/bin/env python3
"""Smoke test for the control server using fake_llama_server.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = Path(os.path.abspath(__file__)).parent


def http(method: str, url: str, body: dict | None = None):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else None
    except HTTPError as exc:
        raw = exc.read()
        payload = json.loads(raw.decode("utf-8")) if raw else {"error": str(exc)}
        return exc.code, payload


def main() -> int:
    models_dir = Path(tempfile.mkdtemp(prefix="server-manager-models-"))
    (models_dir / "a.gguf").write_text("fake", encoding="utf-8")
    (models_dir / "sub").mkdir()
    (models_dir / "sub" / "b.gguf").write_text("fake", encoding="utf-8")

    cfg_path = HERE / "config.smoke.json"
    control_port = 18765
    port1 = 18181
    port2 = 18182
    cfg = {
        "listen_host": "127.0.0.1",
        "listen_port": control_port,
        "token": "",
        "llama": {"binary": str(HERE / "fake_llama_server.py")},
        "ollama": {"binary": "ollama", "base_url": "http://127.0.0.1:11434"},
        "default_model_folder": str(models_dir),
        "ready_timeout_sec": 20,
    }

    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    env = os.environ.copy()
    # Monkey via replacing config.json temporarily
    real_cfg = HERE / "config.json"
    backup = HERE / "config.json.bak_smoke"
    if real_cfg.exists():
        shutil.copy(real_cfg, backup)
    shutil.copy(cfg_path, real_cfg)

    proc = subprocess.Popen(
        [sys.executable, str(HERE / "server.py")],
        cwd=str(HERE),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{control_port}"
    try:
        for _ in range(40):
            try:
                status, _ = http("GET", f"{base}/api/instances")
                if status == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            print("Server did not start")
            return 1

        status, browse = http("GET", f"{base}/api/browse?{urlencode({'path': str(models_dir)})}")
        assert status == 200, browse
        assert "directories" in browse

        status, models = http("GET", f"{base}/api/models?{urlencode({'folder': str(models_dir)})}")
        assert status == 200, models
        assert models["models"] == ["a.gguf", "sub/b.gguf"], models

        bad_body = {
            "backend": "llama.cpp",
            "model_folder": str(models_dir),
            "model": "../outside.gguf",
            "llm_host": "127.0.0.1",
            "llm_port": port1,
            "ollama_host": "127.0.0.1",
            "ollama_port": 11434,
            "launch_args": "",
        }
        status, err = http("POST", f"{base}/api/instances", bad_body)
        assert status == 400, err

        body1 = {
            "backend": "llama.cpp",
            "model_folder": str(models_dir),
            "model": "a.gguf",
            "llm_host": "127.0.0.1",
            "llm_port": port1,
            "ollama_host": "127.0.0.1",
            "ollama_port": 11434,
            "launch_args": "",
        }
        body2 = dict(body1)
        body2["model"] = "sub/b.gguf"
        body2["llm_port"] = port2

        status, i1 = http("POST", f"{base}/api/instances", body1)
        assert status == 202, i1
        status, i2 = http("POST", f"{base}/api/instances", body2)
        assert status == 202, i2

        def wait_ready(inst_id: str) -> dict:
            for _ in range(40):
                status, items = http("GET", f"{base}/api/instances")
                assert status == 200
                for item in items:
                    if item["id"] == inst_id:
                        if item["state"] == "ready":
                            return item
                        if item["state"] == "error":
                            raise AssertionError(item)
                time.sleep(0.25)
            raise AssertionError(f"timeout waiting for {inst_id}")

        wait_ready(i1["id"])
        wait_ready(i2["id"])

        status, out1 = http("GET", f"{base}/api/instances/{i1['id']}/output?cursor=0")
        assert status == 200
        assert "fake-llama ready" in out1["text"], out1
        status, out2 = http("GET", f"{base}/api/instances/{i2['id']}/output?cursor=0")
        assert status == 200
        assert "fake-llama ready" in out2["text"], out2
        assert "a.gguf" in out1["text"]
        assert "b.gguf" in out2["text"]

        status, stopped = http("POST", f"{base}/api/instances/{i1['id']}/stop", {})
        assert status == 200, stopped
        assert stopped["state"] == "stopped"

        status, items = http("GET", f"{base}/api/instances")
        by_id = {i["id"]: i for i in items}
        assert i1["id"] not in by_id, items
        assert by_id[i2["id"]]["state"] == "ready"

        # Stopped instances are removed; restarting the old id must fail.
        status, missing = http("POST", f"{base}/api/instances/{i1['id']}/restart", body1)
        assert status == 404, missing

        # Port from the stopped instance can be reused by a new start.
        status, i3 = http("POST", f"{base}/api/instances", body1)
        assert status == 202, i3
        wait_ready(i3["id"])

        conflict = dict(body1)
        conflict["llm_port"] = port2
        status, err = http("POST", f"{base}/api/instances", conflict)
        assert status == 400, err

        print("SMOKE OK")
        return 0
    finally:
        try:
            status, items = http("GET", f"{base}/api/instances")
            if status == 200 and isinstance(items, list):
                for item in items:
                    http("POST", f"{base}/api/instances/{item['id']}/stop", {})
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if backup.exists():
            shutil.move(str(backup), str(real_cfg))
        shutil.rmtree(models_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
