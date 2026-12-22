#!/usr/bin/env python3
"""LLM Server Manager client."""

from __future__ import annotations

import json
import ntpath
import posixpath
import re
import sys
import tempfile
import time
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

HERE = Path(__file__).absolute().parent
PROFILES_PATH = HERE / "profiles.json"
SERVER_DIR = HERE.parent / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
import llama_update as llama_upd  # noqa: E402

DEFAULT_PROFILE = {
    "name": "Default",
    "control_host": "127.0.0.1",
    "control_port": 8765,
    "token": "",
    "backend": "llama.cpp",
    "model_folder": "",
    "model": "",
    "llama_binary": "",
    "llm_host": "0.0.0.0",
    "llm_port": 8080,
    # Unused backend fields stay empty; only the selected backend is required.
    "ollama_host": "",
    "ollama_port": "",
    "launch_args": "",
}


def normalize_host(value: str, default: str = "") -> str:
    host = (value or "").strip()
    for prefix in ("http://", "https://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix) :]
            break
    host = host.split("/")[0].strip()
    if ":" in host and not host.startswith("["):
        # Allow host:port pasted by mistake; keep only the host part.
        # IPv6 in brackets is left alone.
        maybe_host, maybe_port = host.rsplit(":", 1)
        if maybe_port.isdigit():
            host = maybe_host
    return host or default


def parse_port(value: str, field: str, default: int | None = None) -> int:
    text = (value or "").strip()
    if not text:
        if default is None:
            raise ValueError(f"{field} is required")
        return default
    try:
        port = int(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"{field} must be between 1 and 65535")
    return port


def port_to_field(value: Any) -> str:
    """Render a stored port for the UI; blank means unused/unset."""
    if value is None:
        return ""
    text = str(value).strip()
    if text in ("", "0"):
        return ""
    return text



def is_windows_remote_path(path: str) -> bool:
    path = path or ""
    if re.match(r"^[A-Za-z]:[\\/]", path):
        return True
    if re.match(r"^[A-Za-z]:\\?$", path):
        return True
    if path.startswith("\\\\"):
        return True
    return "\\" in path and not path.startswith("/")


def join_remote_path(base: str, name: str) -> str:
    """Join a folder name onto a remote path using the remote OS rules.

    The client may run on Windows while the server is Mac/Linux. Local pathlib
    would turn /Users into \\Users and break browsing.
    """
    base = (base or "").rstrip()
    name = (name or "").strip()
    if not base:
        return name
    if not name:
        return base
    if is_windows_remote_path(base):
        return ntpath.join(base, name)
    if base == "/":
        return "/" + name.lstrip("/")
    return posixpath.join(base.rstrip("/"), name)


def load_profiles() -> list[dict[str, Any]]:
    path = PROFILES_PATH
    if not path.exists():
        example = HERE / "profiles.example.json"
        if example.exists():
            path = example
        else:
            return [dict(DEFAULT_PROFILE)]
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    profiles = data.get("profiles") if isinstance(data, dict) else data
    if not isinstance(profiles, list) or not profiles:
        return [dict(DEFAULT_PROFILE)]
    cleaned = []
    for item in profiles:
        if not isinstance(item, dict):
            continue
        merged = dict(DEFAULT_PROFILE)
        merged.update(item)
        cleaned.append(merged)
    return cleaned or [dict(DEFAULT_PROFILE)]


def save_profiles(profiles: list[dict[str, Any]]) -> None:
    with PROFILES_PATH.open("w", encoding="utf-8") as f:
        json.dump({"profiles": profiles}, f, indent=2)


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class ApiClient:
    def __init__(self) -> None:
        self.host = "127.0.0.1"
        self.port = 8765
        self.token = ""

    def configure(self, host: str, port: int, token: str) -> None:
        self.host = host.strip() or "127.0.0.1"
        self.port = int(port)
        self.token = (token or "").strip()

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: int = 30,
    ) -> Any:
        url = f"http://{self.host}:{self.port}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except HTTPError as exc:
            detail = ""
            try:
                payload = json.loads(exc.read().decode("utf-8"))
                detail = payload.get("error") or str(payload)
            except Exception:
                detail = str(exc)
            raise ApiError(detail or str(exc), status=exc.code) from exc
        except URLError as exc:
            raise ApiError(f"Cannot reach server at {self.host}:{self.port}: {exc.reason}") from exc

    def defaults(self) -> dict[str, Any]:
        return self._request("GET", "/api/defaults") or {}

    def instances(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/api/instances")
        return data if isinstance(data, list) else []

    def models(self, folder: str) -> list[str]:
        qs = urlencode({"folder": folder})
        data = self._request("GET", f"/api/models?{qs}") or {}
        return list(data.get("models") or [])

    def browse(self, path: str) -> dict[str, Any]:
        qs = urlencode({"path": path})
        return self._request("GET", f"/api/browse?{qs}") or {}

    def output(self, inst_id: str, cursor: int) -> dict[str, Any]:
        qs = urlencode({"cursor": cursor})
        return self._request("GET", f"/api/instances/{quote(inst_id)}/output?{qs}") or {"text": "", "cursor": cursor}

    def start(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/instances", body) or {}

    def restart(self, inst_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/instances/{quote(inst_id)}/restart", body) or {}

    def stop(self, inst_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/instances/{quote(inst_id)}/stop", {}) or {}

    def llama_status(self, binary: str = "") -> dict[str, Any]:
        binary = (binary or "").strip()
        if binary:
            qs = urlencode({"binary": binary})
            return self._request("GET", f"/api/llama/status?{qs}") or {}
        return self._request("GET", "/api/llama/status") or {}

    def llama_releases(self, limit: int = 15, asset: str = "") -> dict[str, Any]:
        params = {"limit": str(limit)}
        asset = (asset or "").strip()
        if asset:
            params["asset"] = asset
        qs = urlencode(params)
        return self._request("GET", f"/api/llama/releases?{qs}", timeout=60) or {}

    def llama_update(self, tag: str, asset: str = "") -> dict[str, Any]:
        body: dict[str, Any] = {"tag": tag}
        asset = (asset or "").strip()
        if asset:
            body["asset"] = asset
        return self._request("POST", "/api/llama/update", body) or {}

    def llama_update_status(self) -> dict[str, Any]:
        return self._request("GET", "/api/llama/update/status") or {}

    def llama_install_upload(
        self,
        archive_path: Path,
        tag: str,
        filename: str,
        timeout: int = 1800,
        on_progress: Any = None,
        runtime: bool = False,
        asset: str = "",
    ) -> dict[str, Any]:
        """Upload a pre-downloaded archive to POST /api/llama/install (raw body)."""
        archive_path = Path(archive_path)
        data = archive_path.read_bytes()
        if on_progress:
            on_progress(len(data))
        url = f"http://{self.host}:{self.port}/api/llama/install"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
            "X-Llama-Tag": tag,
            "X-Llama-Filename": filename,
        }
        if runtime:
            headers["X-Llama-Runtime"] = "1"
        asset = (asset or "").strip()
        if asset:
            headers["X-Llama-Asset"] = asset
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = Request(url, data=data, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except HTTPError as exc:
            detail = ""
            try:
                payload = json.loads(exc.read().decode("utf-8"))
                detail = payload.get("error") or str(payload)
            except Exception:
                detail = str(exc)
            raise ApiError(detail or str(exc), status=exc.code) from exc
        except URLError as exc:
            raise ApiError(f"Cannot reach server at {self.host}:{self.port}: {exc.reason}") from exc


class BrowseDialog(tk.Toplevel):
    def __init__(self, master: tk.Tk, api: ApiClient, start_path: str, mode: str = "folder"):
        super().__init__(master)
        self.mode = mode if mode in ("folder", "file") else "folder"
        self.title("Browse server file" if self.mode == "file" else "Browse server folder")
        self.resizable(True, True)
        self.result: str | None = None
        self.api = api
        # For file mode, start in the parent directory when a file path was given.
        start = start_path or ""
        if self.mode == "file" and start and not start.endswith(("/", "\\")):
            if "/" in start or "\\" in start:
                start = str(Path(start).parent) if is_windows_remote_path(start) else posixpath.dirname(start)
                if start in ("", "."):
                    start = "/" if not is_windows_remote_path(start_path or "") else ""
        self.current_path = start
        self.transient(master)
        self.grab_set()
        self.entries: list[tuple[str, str]] = []

        self.path_var = tk.StringVar(value=self.current_path)
        top = ttk.Frame(self, padding=8)
        top.pack(fill=tk.X)
        ttk.Label(top, text="Path").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.path_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(top, text="Go", command=self.go_path).pack(side=tk.LEFT)

        mid = ttk.Frame(self, padding=(8, 0))
        mid.pack(fill=tk.BOTH, expand=True)
        self.listbox = tk.Listbox(mid)
        self.listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll = ttk.Scrollbar(mid, orient=tk.VERTICAL, command=self.listbox.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<Double-Button-1>", lambda _e: self.enter_selected())

        bottom = ttk.Frame(self, padding=8)
        bottom.pack(fill=tk.X)
        ttk.Button(bottom, text="Up", command=self.go_up).pack(side=tk.LEFT)
        use_label = "Use this file" if self.mode == "file" else "Use this folder"
        ttk.Button(bottom, text=use_label, command=self.use_current).pack(side=tk.RIGHT)
        ttk.Button(bottom, text="Cancel", command=self.destroy).pack(side=tk.RIGHT, padx=6)

        self.parent_path: str | None = None
        self.after(50, self.refresh)
        self.geometry("560x420")

    def go_path(self) -> None:
        self.current_path = self.path_var.get().strip()
        self.refresh()

    def go_up(self) -> None:
        if self.parent_path is None:
            self.current_path = ""
        else:
            self.current_path = self.parent_path
        self.path_var.set(self.current_path)
        self.refresh()

    def enter_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        kind, name = self.entries[int(sel[0])]
        if kind == "dir":
            self.current_path = join_remote_path(self.current_path, name)
            self.path_var.set(self.current_path)
            self.refresh()
            return
        if self.mode == "file":
            self.result = join_remote_path(self.current_path, name)
            self.destroy()

    def use_current(self) -> None:
        if self.mode == "folder":
            if not self.current_path:
                messagebox.showerror("Browse", "Select a folder first.", parent=self)
                return
            self.result = self.current_path
            self.destroy()
            return
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showerror("Browse", "Select a file first.", parent=self)
            return
        kind, name = self.entries[int(sel[0])]
        if kind != "file":
            messagebox.showerror("Browse", "Select a file, or double-click a folder to open it.", parent=self)
            return
        self.result = join_remote_path(self.current_path, name)
        self.destroy()

    def refresh(self) -> None:
        path = self.current_path

        def work() -> None:
            try:
                data = self.api.browse(path)
                self.after(0, lambda: self._apply(data, None, fallback=False))
            except Exception as exc:
                # If a stale Windows path is open against a Mac/Linux server,
                # fall back to the remote root listing.
                if path:
                    try:
                        data = self.api.browse("")
                        msg = str(exc)
                        self.after(
                            0,
                            lambda data=data, msg=msg: self._apply(
                                data,
                                None,
                                fallback=True,
                                fallback_msg=msg,
                            ),
                        )
                        return
                    except Exception:
                        pass
                self.after(0, lambda e=exc: self._apply(None, e, fallback=False))

        threading.Thread(target=work, daemon=True).start()

    def _apply(
        self,
        data: dict[str, Any] | None,
        err: Exception | None,
        fallback: bool = False,
        fallback_msg: str = "",
    ) -> None:
        if err is not None:
            messagebox.showerror("Browse", str(err), parent=self)
            return
        assert data is not None
        self.current_path = data.get("path") or ""
        self.parent_path = data.get("parent")
        self.path_var.set(self.current_path)
        self.listbox.delete(0, tk.END)
        self.entries = []
        for name in data.get("directories") or []:
            self.entries.append(("dir", name))
            self.listbox.insert(tk.END, f"[dir]  {name}")
        if self.mode == "file":
            for name in data.get("files") or []:
                self.entries.append(("file", name))
                self.listbox.insert(tk.END, f"[file] {name}")
        if fallback:
            messagebox.showinfo(
                "Browse",
                "Could not open the previous folder on this server.\n"
                f"{fallback_msg}\n\nShowing the server root instead.",
                parent=self,
            )


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("LLM Server Manager")
        self.geometry("980x820")
        self.minsize(860, 700)

        self.api = ApiClient()
        self.profiles = load_profiles()
        self.selection_kind: str = "profile"  # "profile" | "instance"
        self.selected_profile_index: int = 0
        self.selected_instance_id: str | None = None
        self.output_cursor = 0
        self._poll_after: str | None = None
        self._loading_fields = False
        self.instances_cache: list[dict[str, Any]] = []
        self._llama_update_poll_after: str | None = None
        self._last_llama_asset: str = ""

        self._build_vars()
        self._build_ui()
        self._refresh_profile_list()
        self._select_profile(0, load_fields=True)
        self.after(200, self.refresh_all)
        self._schedule_poll()

    def _build_vars(self) -> None:
        self.profile_name = tk.StringVar()
        self.control_host = tk.StringVar()
        self.control_port = tk.StringVar()
        self.token = tk.StringVar()
        self.backend = tk.StringVar(value="llama.cpp")
        self.model_folder = tk.StringVar()
        self.model = tk.StringVar()
        self.llama_binary = tk.StringVar()
        self.llm_host = tk.StringVar()
        self.llm_port = tk.StringVar()
        self.ollama_host = tk.StringVar()
        self.ollama_port = tk.StringVar()
        self.launch_args = tk.StringVar()
        self.llama_version = tk.StringVar(value="(not loaded)")
        self.llama_release_tag = tk.StringVar(value="latest")
        self.llama_package = tk.StringVar(value="")
        self.llama_update_status = tk.StringVar(value="")
        self.llama_proxy_download = tk.BooleanVar(value=False)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=8)
        root.pack(fill=tk.BOTH, expand=True)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(1, weight=1)

        left = ttk.Frame(root)
        left.grid(row=0, column=0, rowspan=3, sticky="nsw", padx=(0, 8))
        left.rowconfigure(1, weight=1)
        left.rowconfigure(4, weight=1)

        ttk.Label(left, text="Profiles").grid(row=0, column=0, sticky="w")
        self.profile_list = tk.Listbox(left, height=10, exportselection=False)
        self.profile_list.grid(row=1, column=0, sticky="nsew")
        self.profile_list.bind("<<ListboxSelect>>", self._on_profile_select)

        pbtns = ttk.Frame(left)
        pbtns.grid(row=2, column=0, sticky="ew", pady=4)
        ttk.Button(pbtns, text="Save", command=self.save_profile).pack(side=tk.LEFT)
        ttk.Button(pbtns, text="Rename", command=self.rename_profile).pack(side=tk.LEFT, padx=4)
        ttk.Button(pbtns, text="Delete", command=self.delete_profile).pack(side=tk.LEFT)
        ttk.Button(pbtns, text="New", command=self.new_profile).pack(side=tk.LEFT, padx=4)

        ttk.Label(left, text="Instances").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.instance_list = tk.Listbox(left, height=12, exportselection=False)
        self.instance_list.grid(row=4, column=0, sticky="nsew")
        self.instance_list.bind("<<ListboxSelect>>", self._on_instance_select)

        form = ttk.LabelFrame(root, text="Connection & launch", padding=8)
        form.grid(row=0, column=1, sticky="nsew")
        for i in range(4):
            form.columnconfigure(i, weight=1 if i % 2 == 1 else 0)

        def row(label: str, r: int, var: tk.StringVar, c: int = 0, span: int = 1) -> ttk.Entry:
            ttk.Label(form, text=label).grid(row=r, column=c, sticky="w", padx=(0, 4), pady=2)
            entry = ttk.Entry(form, textvariable=var)
            entry.grid(row=r, column=c + 1, columnspan=span, sticky="ew", pady=2)
            return entry

        row("Server IP", 0, self.control_host, 0)
        row("Server port", 0, self.control_port, 2)
        row("Token", 1, self.token, 0, span=3)
        ttk.Button(form, text="Refresh", command=self.refresh_all).grid(row=1, column=4, padx=(6, 0))

        ttk.Label(form, text="Backend").grid(row=2, column=0, sticky="w", pady=2)
        self.backend_combo = ttk.Combobox(
            form,
            textvariable=self.backend,
            values=["llama.cpp", "ollama"],
            state="readonly",
            width=16,
        )
        self.backend_combo.grid(row=2, column=1, sticky="w", pady=2)
        self.backend_combo.bind("<<ComboboxSelected>>", self._on_backend_change)

        ttk.Label(form, text="Model folder").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Entry(form, textvariable=self.model_folder).grid(row=3, column=1, columnspan=2, sticky="ew", pady=2)
        ttk.Button(form, text="Browse", command=self.browse_folder).grid(row=3, column=3, sticky="w", padx=4)
        ttk.Button(form, text="List models", command=self.reload_models).grid(row=3, column=4, sticky="w")

        ttk.Label(form, text="Model").grid(row=4, column=0, sticky="w", pady=2)
        self.model_combo = ttk.Combobox(form, textvariable=self.model, values=[])
        self.model_combo.grid(row=4, column=1, columnspan=4, sticky="ew", pady=2)

        ttk.Label(form, text="llama.cpp binary").grid(row=5, column=0, sticky="w", pady=2)
        self.llama_binary_entry = ttk.Entry(form, textvariable=self.llama_binary)
        self.llama_binary_entry.grid(row=5, column=1, columnspan=3, sticky="ew", pady=2)
        self.browse_llama_btn = ttk.Button(form, text="Browse", command=self.browse_llama_binary)
        self.browse_llama_btn.grid(row=5, column=4, sticky="w")

        self.llm_host_entry = row("llama.cpp IP", 6, self.llm_host, 0)
        self.llm_port_entry = row("llama.cpp port", 6, self.llm_port, 2)
        self.ollama_host_entry = row("Ollama IP", 7, self.ollama_host, 0)
        self.ollama_port_entry = row("Ollama port", 7, self.ollama_port, 2)
        row("Launch args", 8, self.launch_args, 0, span=4)
        self._apply_backend_field_state()

        actions = ttk.Frame(form)
        actions.grid(row=9, column=0, columnspan=5, sticky="ew", pady=(8, 0))
        ttk.Button(actions, text="Start", command=self.start_instance).pack(side=tk.LEFT)
        ttk.Button(actions, text="Restart", command=self.restart_instance).pack(side=tk.LEFT, padx=6)
        ttk.Button(actions, text="Stop", command=self.stop_instance).pack(side=tk.LEFT)

        llama_upd = ttk.LabelFrame(form, text="llama.cpp binary update", padding=6)
        llama_upd.grid(row=10, column=0, columnspan=5, sticky="ew", pady=(10, 0))
        for i in range(5):
            llama_upd.columnconfigure(i, weight=1 if i in (1, 2) else 0)
        ttk.Label(llama_upd, text="Installed version").grid(row=0, column=0, sticky="w")
        ttk.Label(llama_upd, textvariable=self.llama_version, wraplength=640).grid(
            row=0, column=1, columnspan=4, sticky="w"
        )
        ttk.Label(llama_upd, text="Release tag").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.llama_release_combo = ttk.Combobox(
            llama_upd,
            textvariable=self.llama_release_tag,
            values=["latest"],
            width=28,
        )
        self.llama_release_combo.grid(row=1, column=1, sticky="ew", pady=(4, 0))
        ttk.Button(llama_upd, text="List releases", command=self.refresh_llama_releases).grid(
            row=1, column=2, sticky="w", padx=4, pady=(4, 0)
        )
        ttk.Button(llama_upd, text="Refresh status", command=self.refresh_llama_status).grid(
            row=1, column=3, sticky="w", pady=(4, 0)
        )
        ttk.Button(llama_upd, text="Update binary", command=self.start_llama_update).grid(
            row=1, column=4, sticky="e", pady=(4, 0)
        )
        ttk.Label(llama_upd, text="Package").grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.llama_package_combo = ttk.Combobox(
            llama_upd,
            textvariable=self.llama_package,
            values=[],
            width=36,
            state="readonly",
        )
        self.llama_package_combo.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Checkbutton(
            llama_upd,
            text="Proxy download via this PC (for offline server hosts)",
            variable=self.llama_proxy_download,
        ).grid(row=3, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(llama_upd, textvariable=self.llama_update_status, wraplength=720).grid(
            row=4, column=0, columnspan=5, sticky="w", pady=(4, 0)
        )

        out_frame = ttk.LabelFrame(root, text="Instance output", padding=8)
        out_frame.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        out_frame.rowconfigure(0, weight=1)
        out_frame.columnconfigure(0, weight=1)
        self.output_text = tk.Text(out_frame, height=16, wrap=tk.WORD, state=tk.DISABLED)
        self.output_text.grid(row=0, column=0, sticky="nsew")
        out_scroll = ttk.Scrollbar(out_frame, orient=tk.VERTICAL, command=self.output_text.yview)
        out_scroll.grid(row=0, column=1, sticky="ns")
        self.output_text.configure(yscrollcommand=out_scroll.set)

        log_frame = ttk.LabelFrame(root, text="Status log", padding=8)
        log_frame.grid(row=2, column=1, sticky="nsew", pady=(8, 0))
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=8, wrap=tk.WORD, state=tk.DISABLED)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

    def log(self, message: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, message.rstrip() + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _configure_api_from_fields(self) -> None:
        port = parse_port(self.control_port.get(), "Server port")
        host = normalize_host(self.control_host.get(), "127.0.0.1")
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        self.api.configure(host, port, self.token.get())

    def _on_backend_change(self, _event: Any = None) -> None:
        if self._loading_fields:
            return
        self._apply_backend_field_state(clear_inactive=True)

    def _apply_backend_field_state(self, clear_inactive: bool = False) -> None:
        backend = self.backend.get().strip() or "llama.cpp"
        llama_mode = backend == "llama.cpp"
        llama_state = tk.NORMAL if llama_mode else tk.DISABLED
        ollama_state = tk.DISABLED if llama_mode else tk.NORMAL
        for widget in (
            self.llama_binary_entry,
            self.browse_llama_btn,
            self.llm_host_entry,
            self.llm_port_entry,
        ):
            widget.configure(state=llama_state)
        for widget in (self.ollama_host_entry, self.ollama_port_entry):
            widget.configure(state=ollama_state)
        if clear_inactive:
            if llama_mode:
                self.ollama_host.set("")
                self.ollama_port.set("")
            else:
                self.llama_binary.set("")
                self.llm_host.set("")
                self.llm_port.set("")

    def _fields_body(self) -> dict[str, Any]:
        backend = self.backend.get().strip() or "llama.cpp"
        model = self.model.get().strip()
        folder = self.model_folder.get().strip()
        if not folder:
            raise ValueError("Model folder is required")
        if not model:
            raise ValueError("Select a model")

        if backend == "llama.cpp":
            llm_host = normalize_host(self.llm_host.get(), "")
            if not llm_host:
                raise ValueError("llama.cpp IP is required")
            llm_port = parse_port(self.llm_port.get(), "llama.cpp port")
            return {
                "backend": backend,
                "model_folder": folder,
                "model": model,
                "llama_binary": self.llama_binary.get().strip(),
                "llm_host": llm_host,
                "llm_port": llm_port,
                "ollama_host": "",
                "ollama_port": "",
                "launch_args": self.launch_args.get(),
            }

        ollama_host = normalize_host(self.ollama_host.get(), "")
        if not ollama_host:
            raise ValueError("Ollama IP is required")
        ollama_port = parse_port(self.ollama_port.get(), "Ollama port")
        return {
            "backend": backend,
            "model_folder": folder,
            "model": model,
            "llama_binary": "",
            "llm_host": "",
            "llm_port": "",
            "ollama_host": ollama_host,
            "ollama_port": ollama_port,
            "launch_args": self.launch_args.get(),
        }

    def _current_profile_index(self) -> int:
        if self.profiles:
            return max(0, min(self.selected_profile_index, len(self.profiles) - 1))
        return 0

    def _clear_profile_selection_ui(self) -> None:
        self.profile_list.selection_clear(0, tk.END)

    def _clear_instance_selection_ui(self) -> None:
        self.instance_list.selection_clear(0, tk.END)

    def _refresh_profile_list(self) -> None:
        self.profile_list.delete(0, tk.END)
        for profile in self.profiles:
            self.profile_list.insert(tk.END, profile.get("name") or "Unnamed")
        if not self.profiles:
            return
        self.selected_profile_index = max(0, min(self.selected_profile_index, len(self.profiles) - 1))
        if self.selection_kind == "profile":
            self._loading_fields = True
            try:
                self.profile_list.selection_clear(0, tk.END)
                self.profile_list.selection_set(self.selected_profile_index)
                self.profile_list.activate(self.selected_profile_index)
                self.profile_list.see(self.selected_profile_index)
            finally:
                self._loading_fields = False
        else:
            self._clear_profile_selection_ui()

    def _select_profile(self, idx: int, load_fields: bool = True) -> None:
        if not self.profiles:
            return
        idx = max(0, min(idx, len(self.profiles) - 1))
        self.selection_kind = "profile"
        self.selected_profile_index = idx
        self.selected_instance_id = None
        self._loading_fields = True
        try:
            self._clear_instance_selection_ui()
            self.profile_list.selection_clear(0, tk.END)
            self.profile_list.selection_set(idx)
            self.profile_list.activate(idx)
            self.profile_list.see(idx)
        finally:
            self._loading_fields = False
        if load_fields:
            self._load_profile_into_fields(self.profiles[idx])
            # Connection target changed — reload llama status/path from that server.
            self.llama_version.set("(loading from selected profile host...)")
            self.llama_update_status.set("")
            self.refresh_all()
        self._reset_output_pane()

    def _select_instance(self, inst: dict[str, Any], load_fields: bool = True, reset_output: bool = True) -> None:
        inst_id = inst.get("id")
        if not inst_id:
            return
        self.selection_kind = "instance"
        self.selected_instance_id = str(inst_id)
        self._loading_fields = True
        try:
            self._clear_profile_selection_ui()
            # Instance list highlight is restored by _update_instance_list / caller.
            for idx, cached in enumerate(self.instances_cache):
                if cached.get("id") == inst_id:
                    self.instance_list.selection_clear(0, tk.END)
                    self.instance_list.selection_set(idx)
                    self.instance_list.activate(idx)
                    self.instance_list.see(idx)
                    break
        finally:
            self._loading_fields = False
        if load_fields:
            self._load_instance_into_fields(inst)
        if reset_output:
            self._reset_output_pane()
            self._fetch_output(reset=True)

    def _load_profile_into_fields(self, profile: dict[str, Any]) -> None:
        self._loading_fields = True
        try:
            backend = str(profile.get("backend") or "llama.cpp")
            self.profile_name.set(profile.get("name") or "Default")
            self.control_host.set(str(profile.get("control_host") or "127.0.0.1"))
            self.control_port.set(str(profile.get("control_port") or 8765))
            self.token.set(str(profile.get("token") or ""))
            host = normalize_host(self.control_host.get(), "127.0.0.1")
            # Offline remote hosts (e.g. Mac) need Windows to fetch GitHub assets.
            self.llama_proxy_download.set(host not in ("127.0.0.1", "localhost", "::1"))
            self.backend.set(backend)
            self.model_folder.set(str(profile.get("model_folder") or ""))
            self.model.set(str(profile.get("model") or ""))
            self.llama_binary.set(str(profile.get("llama_binary") or ""))
            self.llm_host.set(str(profile.get("llm_host") or ""))
            self.llm_port.set(port_to_field(profile.get("llm_port")))
            self.ollama_host.set(str(profile.get("ollama_host") or ""))
            self.ollama_port.set(port_to_field(profile.get("ollama_port")))
            self.launch_args.set(str(profile.get("launch_args") or ""))
            # Clear leftover inactive-backend values from older profile saves.
            if backend == "llama.cpp":
                self.ollama_host.set("")
                self.ollama_port.set("")
            else:
                self.llama_binary.set("")
                self.llm_host.set("")
                self.llm_port.set("")
            self._apply_backend_field_state()
        finally:
            self._loading_fields = False

    def _collect_profile_from_fields(self, name: str) -> dict[str, Any]:
        control_host = normalize_host(self.control_host.get(), "127.0.0.1")
        control_port = parse_port(self.control_port.get(), "Server port", default=8765)
        backend = self.backend.get().strip() or "llama.cpp"
        if backend == "llama.cpp":
            llm_host = normalize_host(self.llm_host.get(), "")
            if not llm_host:
                raise ValueError("llama.cpp IP is required")
            llm_port = parse_port(self.llm_port.get(), "llama.cpp port")
            return {
                "name": name,
                "control_host": control_host,
                "control_port": control_port,
                "token": self.token.get(),
                "backend": backend,
                "model_folder": self.model_folder.get().strip(),
                "model": self.model.get().strip(),
                "llama_binary": self.llama_binary.get().strip(),
                "llm_host": llm_host,
                "llm_port": llm_port,
                "ollama_host": "",
                "ollama_port": "",
                "launch_args": self.launch_args.get(),
            }

        ollama_host = normalize_host(self.ollama_host.get(), "")
        if not ollama_host:
            raise ValueError("Ollama IP is required")
        ollama_port = parse_port(self.ollama_port.get(), "Ollama port")
        return {
            "name": name,
            "control_host": control_host,
            "control_port": control_port,
            "token": self.token.get(),
            "backend": backend,
            "model_folder": self.model_folder.get().strip(),
            "model": self.model.get().strip(),
            "llama_binary": "",
            "llm_host": "",
            "llm_port": "",
            "ollama_host": ollama_host,
            "ollama_port": ollama_port,
            "launch_args": self.launch_args.get(),
        }

    def _require_profile_selection(self, action: str) -> int | None:
        if self.selection_kind != "profile" or not self.profile_list.curselection():
            messagebox.showinfo(action, "Select a profile first.", parent=self)
            return None
        return self._current_profile_index()

    def _on_profile_select(self, _event: Any = None) -> None:
        if self._loading_fields:
            return
        sel = self.profile_list.curselection()
        if not sel:
            return
        self._select_profile(int(sel[0]), load_fields=True)

    def save_profile(self) -> None:
        idx = self._require_profile_selection("Save profile")
        if idx is None:
            return
        try:
            name = self.profiles[idx].get("name") if self.profiles else "Default"
            profile = self._collect_profile_from_fields(name or "Default")
            if not self.profiles:
                self.profiles = [profile]
            else:
                self.profiles[idx] = profile
            save_profiles(self.profiles)
            self.selected_profile_index = idx
            self._refresh_profile_list()
            self.log(f"Saved profile '{profile['name']}'.")
        except Exception as exc:
            messagebox.showerror("Save profile", str(exc), parent=self)

    def rename_profile(self) -> None:
        idx = self._require_profile_selection("Rename profile")
        if idx is None or not self.profiles:
            return
        current = self.profiles[idx].get("name") or "Default"
        name = simpledialog.askstring("Rename profile", "New name:", initialvalue=current, parent=self)
        if not name:
            return
        try:
            profile = self._collect_profile_from_fields(name.strip())
            self.profiles[idx] = profile
            save_profiles(self.profiles)
            self.selected_profile_index = idx
            self._refresh_profile_list()
            self.log(f"Renamed profile to '{name.strip()}'.")
        except Exception as exc:
            messagebox.showerror("Rename profile", str(exc), parent=self)

    def delete_profile(self) -> None:
        if len(self.profiles) <= 1:
            messagebox.showinfo("Delete profile", "Keep at least one profile.", parent=self)
            return
        idx = self._require_profile_selection("Delete profile")
        if idx is None:
            return
        name = self.profiles[idx].get("name")
        if not messagebox.askyesno("Delete profile", f"Delete profile '{name}'?", parent=self):
            return
        del self.profiles[idx]
        save_profiles(self.profiles)
        next_idx = min(idx, len(self.profiles) - 1)
        self._refresh_profile_list()
        self._select_profile(next_idx, load_fields=True)
        self.log(f"Deleted profile '{name}'.")

    def new_profile(self) -> None:
        name = simpledialog.askstring("New profile", "Name:", initialvalue="New profile", parent=self)
        if not name:
            return
        profile = dict(DEFAULT_PROFILE)
        profile["name"] = name.strip()
        try:
            self._configure_api_from_fields()
            defaults = self.api.defaults()
            if defaults.get("default_model_folder"):
                profile["model_folder"] = defaults["default_model_folder"]
            if defaults.get("default_llama_binary"):
                profile["llama_binary"] = defaults["default_llama_binary"]
            # Do not prefill Ollama fields for llama.cpp profiles.
        except Exception:
            pass
        self.profiles.append(profile)
        save_profiles(self.profiles)
        self._refresh_profile_list()
        self._select_profile(len(self.profiles) - 1, load_fields=True)
        self.log(f"Created profile '{profile['name']}'.")

    def browse_folder(self) -> None:
        try:
            self._configure_api_from_fields()
        except Exception as exc:
            messagebox.showerror("Browse", str(exc), parent=self)
            return
        dialog = BrowseDialog(self, self.api, self.model_folder.get().strip(), mode="folder")
        self.wait_window(dialog)
        if dialog.result:
            self.model_folder.set(dialog.result)
            self.reload_models()

    def browse_llama_binary(self) -> None:
        try:
            self._configure_api_from_fields()
        except Exception as exc:
            messagebox.showerror("Browse", str(exc), parent=self)
            return
        dialog = BrowseDialog(self, self.api, self.llama_binary.get().strip(), mode="file")
        self.wait_window(dialog)
        if dialog.result:
            self.llama_binary.set(dialog.result)

    def reload_models(self) -> None:
        folder = self.model_folder.get().strip()
        if not folder:
            self.log("Set a model folder first.")
            return

        def work() -> None:
            try:
                self._configure_api_from_fields()
                models = self.api.models(folder)
                self.after(0, lambda: self._apply_models(models, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_models([], e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_models(self, models: list[str], err: Exception | None) -> None:
        if err is not None:
            self.log(f"Models error: {err}")
            return
        current = self.model.get().strip()
        self.model_combo["values"] = models
        if current in models:
            self.model.set(current)
        elif models:
            self.model.set(models[0])
        else:
            self.model.set("")
        self.log(f"Loaded {len(models)} model(s) from folder.")

    def refresh_all(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                instances = self.api.instances()
                folder = self.model_folder.get().strip()
                models = self.api.models(folder) if folder else []
                llama_status = None
                try:
                    llama_status = self.api.llama_status(self.llama_binary.get())
                except Exception:
                    llama_status = None
                self.after(0, lambda: self._apply_refresh(instances, models, llama_status, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_refresh([], [], None, e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_refresh(
        self,
        instances: list[dict[str, Any]],
        models: list[str],
        llama_status: dict[str, Any] | None,
        err: Exception | None,
    ) -> None:
        if err is not None:
            self.log(f"Refresh error: {err}")
            return
        self._update_instance_list(instances)
        if models:
            current = self.model.get().strip()
            self.model_combo["values"] = models
            if current in models:
                self.model.set(current)
            elif not current:
                self.model.set(models[0])
        if llama_status is not None:
            self._apply_llama_status(llama_status)
        self.log(f"Refreshed {len(instances)} instance(s).")

    def refresh_llama_status(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                data = self.api.llama_status(self.llama_binary.get())
                self.after(0, lambda: self._apply_llama_status(data, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_llama_status(None, e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_llama_status(
        self,
        data: dict[str, Any] | None,
        err: Exception | None = None,
    ) -> None:
        if err is not None:
            self.llama_version.set(f"Error: {err}")
            self.llama_update_status.set("")
            return
        if not data:
            self.llama_version.set("(unavailable - restart server with llama-update support)")
            return
        version = data.get("version") or {}
        ver_text = version.get("version") or version.get("error") or "(unknown)"
        binary = (
            data.get("probed_binary")
            or version.get("binary")
            or data.get("installed_binary")
            or data.get("configured_binary")
            or ""
        )
        asset = data.get("asset") or ""
        if asset:
            self._last_llama_asset = str(asset)
        self._apply_llama_package_choices(data.get("package_choices") or [], asset)
        install_dir = data.get("install_dir") or ""
        host = f"{self.api.host}:{self.api.port}"
        self.llama_version.set(
            f"{ver_text} | host={host} | asset={asset} | {binary or install_dir}"
        )
        job = data.get("job") or {}
        if job.get("state") and job.get("state") != "idle":
            self.llama_update_status.set(
                f"Update {job.get('state')}: {job.get('message') or ''} ({job.get('tag') or ''})"
            )
        elif not self.llama_update_status.get().startswith("Update running"):
            self.llama_update_status.set(
                f"Host {host} | install dir: {install_dir}"
                + ("" if data.get("enabled", True) else " (disabled)")
            )
        # Fill empty binary field from the selected server; keep explicit profile paths.
        if binary and not self.llama_binary.get().strip():
            self.llama_binary.set(binary)

    def _package_key_from_ui(self) -> str:
        raw = self.llama_package.get().strip()
        if "(" in raw and raw.endswith(")"):
            return raw[raw.rfind("(") + 1 : -1].strip()
        return raw

    def _apply_llama_package_choices(self, choices: list[Any], current_asset: str = "") -> None:
        labels: list[str] = []
        key_to_label: dict[str, str] = {}
        for item in choices:
            if isinstance(item, dict):
                key = str(item.get("key") or "").strip()
                label = str(item.get("label") or key).strip()
            else:
                key = str(item).strip()
                label = key
            if not key:
                continue
            labels.append(label)
            key_to_label[key] = label
        if not labels:
            wanted = (current_asset or self._last_llama_asset or "").strip()
            fallback = llama_upd.package_choices_for_asset(wanted or llama_upd.detect_asset_key())
            self._apply_llama_package_choices(fallback, current_asset)
            return
        ui_key = self._package_key_from_ui()
        host_key = (current_asset or self._last_llama_asset or "").strip()
        selected_key = ""
        if ui_key and ui_key in key_to_label:
            selected_key = ui_key
        elif host_key and host_key in key_to_label:
            selected_key = host_key
        self.llama_package_combo["values"] = labels
        if selected_key:
            self.llama_package.set(key_to_label[selected_key])
        else:
            self.llama_package.set(labels[0])

    def _target_llama_asset(self) -> str:
        selected = self._package_key_from_ui()
        if selected:
            return selected
        return (self._last_llama_asset or "").strip() or llama_upd.detect_asset_key()

    def refresh_llama_releases(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                if self.llama_proxy_download.get():
                    # List from GitHub on this PC using the remote server's asset key.
                    try:
                        status = self.api.llama_status(self.llama_binary.get())
                        if status.get("asset"):
                            self._last_llama_asset = str(status["asset"])
                    except Exception:
                        pass
                    asset = self._target_llama_asset()
                    releases = llama_upd.list_releases(20)
                    data = {
                        "asset": asset,
                        "proxy": True,
                        "package_choices": llama_upd.package_choices_for_asset(asset),
                        "releases": [
                            {
                                "tag": r["tag"],
                                "name": r["name"],
                                "published_at": r["published_at"],
                                "prerelease": r["prerelease"],
                                "has_matching_asset": llama_upd.release_has_binary_asset(r, asset),
                            }
                            for r in releases
                        ],
                    }
                else:
                    data = self.api.llama_releases(20, self._target_llama_asset())
                self.after(0, lambda: self._apply_llama_releases(data, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_llama_releases(None, e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_llama_releases(
        self,
        data: dict[str, Any] | None,
        err: Exception | None,
    ) -> None:
        if err is not None:
            self.log(f"Release list error: {err}")
            return
        assert data is not None
        tags = ["latest"]
        for item in data.get("releases") or []:
            tag = str(item.get("tag") or "").strip()
            if not tag:
                continue
            marker = "" if item.get("has_matching_asset") else " (no matching asset)"
            tags.append(f"{tag}{marker}")
        self.llama_release_combo["values"] = tags
        self.llama_release_tag.set("latest")
        if data.get("package_choices"):
            self._apply_llama_package_choices(data.get("package_choices") or [], str(data.get("asset") or ""))
        via = "via this PC" if data.get("proxy") else "from server"
        self.log(
            f"Loaded {len(data.get('releases') or [])} llama.cpp release(s) "
            f"for asset '{data.get('asset')}' ({via})."
        )

    def start_llama_update(self) -> None:
        raw = self.llama_release_tag.get().strip() or "latest"
        tag = raw.split()[0]
        asset = self._target_llama_asset()
        proxy = bool(self.llama_proxy_download.get())
        mode = (
            "Download on this PC, then upload/install on the server host"
            if proxy
            else "Download and install on the selected server host"
        )
        if not messagebox.askyesno(
            "Update llama.cpp",
            f"{mode} for release '{tag}' using package '{asset}'.\n\n"
            "Running llama.cpp instances must already be stopped.",
            parent=self,
        ):
            return

        def work() -> None:
            try:
                self._configure_api_from_fields()
                if proxy:
                    data = self._proxy_llama_update(tag, asset)
                else:
                    data = self.api.llama_update(tag, asset)
                self.after(0, lambda: self._after_llama_update_started(data, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._after_llama_update_started(None, e))

        self.llama_update_status.set(
            f"{'Proxy-downloading' if proxy else 'Starting update for'} {tag}..."
        )
        threading.Thread(target=work, daemon=True).start()

    def _proxy_llama_update(self, tag: str, asset_key: str = "") -> dict[str, Any]:
        """Download the selected package on this PC, then POST it for install."""
        asset_key = (asset_key or self._target_llama_asset()).strip()
        self.after(
            0,
            lambda: self.llama_update_status.set(
                f"Proxy: resolving '{tag}' for asset '{asset_key}' on this PC..."
            ),
        )

        def progress(n: int) -> None:
            self.after(
                0,
                lambda n=n: self.llama_update_status.set(
                    f"Proxy: downloaded {n // (1024 * 1024)} MiB on this PC..."
                ),
            )

        with tempfile.TemporaryDirectory(prefix="llm-server-manager-llama-") as tmp:
            tag_name, archive, asset, runtime_archive, runtime_asset = llama_upd.download_release_bundle(
                tag,
                asset_key,
                Path(tmp),
                on_progress=progress,
            )
            size = archive.stat().st_size
            self.after(
                0,
                lambda: self.llama_update_status.set(
                    f"Proxy: uploading {asset['name']} ({size // (1024 * 1024)} MiB) to server..."
                ),
            )
            result = self.api.llama_install_upload(
                archive,
                tag=tag_name,
                filename=asset["name"],
                asset=asset_key,
            )
            if runtime_archive is not None and runtime_asset is not None:
                # Wait until the main archive install finishes before adding runtime DLLs.
                deadline = time.time() + 600
                while time.time() < deadline:
                    job = self.api.llama_update_status()
                    state = str(job.get("state") or "")
                    if state == "ok":
                        break
                    if state == "error":
                        raise RuntimeError(job.get("message") or "Remote install failed")
                    time.sleep(1)
                else:
                    raise TimeoutError("Timed out waiting for remote llama.cpp install")
                runtime_size = runtime_archive.stat().st_size
                self.after(
                    0,
                    lambda: self.llama_update_status.set(
                        f"Proxy: uploading {runtime_asset['name']} ({runtime_size // (1024 * 1024)} MiB)..."
                    ),
                )
                self.api.llama_install_upload(
                    runtime_archive,
                    tag=tag_name,
                    filename=runtime_asset["name"],
                    runtime=True,
                    asset=asset_key,
                )
            return result

    def _after_llama_update_started(
        self,
        data: dict[str, Any] | None,
        err: Exception | None,
    ) -> None:
        if err is not None:
            self.log(f"llama.cpp update error: {err}")
            self.llama_update_status.set(f"Error: {err}")
            return
        assert data is not None
        self.log(f"llama.cpp update started ({data.get('tag') or ''}).")
        self.llama_update_status.set(f"Update running: {data.get('message') or ''}")
        self._schedule_llama_update_poll()

    def _schedule_llama_update_poll(self) -> None:
        if self._llama_update_poll_after is not None:
            try:
                self.after_cancel(self._llama_update_poll_after)
            except Exception:
                pass
            self._llama_update_poll_after = None
        self._llama_update_poll_after = self.after(1000, self._poll_llama_update)

    def _poll_llama_update(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                data = self.api.llama_update_status()
                self.after(0, lambda: self._apply_llama_update_poll(data, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_llama_update_poll(None, e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_llama_update_poll(
        self,
        data: dict[str, Any] | None,
        err: Exception | None,
    ) -> None:
        if err is not None:
            self.llama_update_status.set(f"Update poll error: {err}")
            return
        assert data is not None
        state = data.get("state") or "idle"
        message = data.get("message") or ""
        self.llama_update_status.set(f"Update {state}: {message}")
        if state == "running":
            self._schedule_llama_update_poll()
            return
        if state == "ok":
            binary = str(data.get("binary") or "").strip()
            if binary:
                self.llama_binary.set(binary)
                self.log(f"llama.cpp update complete. Binary: {binary}")
            else:
                self.log("llama.cpp update complete.")
            self.refresh_llama_status()
            return
        if state == "error":
            self.log(f"llama.cpp update failed: {message}")
            log_tail = (data.get("log") or "").strip().splitlines()
            if log_tail:
                self.log(log_tail[-1])

    def _update_instance_list(self, instances: list[dict[str, Any]]) -> None:
        self.instances_cache = instances
        selected = self.selected_instance_id if self.selection_kind == "instance" else None
        self.instance_list.delete(0, tk.END)
        selected_index = None
        for idx, inst in enumerate(instances):
            listen = f"{inst.get('listen_host')}:{inst.get('listen_port')}"
            line = f"{inst.get('id')} | {inst.get('backend')} | {inst.get('model')} | {listen} | {inst.get('state')}"
            self.instance_list.insert(tk.END, line)
            if selected is not None and inst.get("id") == selected:
                selected_index = idx
        if self.selection_kind != "instance":
            self._clear_instance_selection_ui()
            return
        if selected_index is not None:
            self._loading_fields = True
            try:
                self.instance_list.selection_set(selected_index)
                self.instance_list.activate(selected_index)
                self.instance_list.see(selected_index)
            finally:
                self._loading_fields = False
        elif selected is not None:
            # Selected instance disappeared.
            self.selected_instance_id = None
            self._clear_instance_selection_ui()
            if self.profiles:
                self._select_profile(self._current_profile_index(), load_fields=True)

    def _on_instance_select(self, _event: Any = None) -> None:
        if self._loading_fields:
            return
        sel = self.instance_list.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx >= len(self.instances_cache):
            return
        self._select_instance(self.instances_cache[idx], load_fields=True, reset_output=True)

    def _load_instance_into_fields(self, inst: dict[str, Any]) -> None:
        self._loading_fields = True
        try:
            # Keep server connection fields from the last profile; instances do not own them.
            backend = str(inst.get("backend") or "llama.cpp")
            self.backend.set(backend)
            self.model_folder.set(str(inst.get("model_folder") or ""))
            self.model.set(str(inst.get("model") or ""))
            self.llama_binary.set(str(inst.get("llama_binary") or ""))
            self.llm_host.set(str(inst.get("llm_host") or ""))
            self.llm_port.set(port_to_field(inst.get("llm_port")))
            self.ollama_host.set(str(inst.get("ollama_host") or ""))
            self.ollama_port.set(port_to_field(inst.get("ollama_port")))
            self.launch_args.set(str(inst.get("launch_args") or ""))
            if backend == "llama.cpp":
                self.ollama_host.set("")
                self.ollama_port.set("")
            else:
                self.llama_binary.set("")
                self.llm_host.set("")
                self.llm_port.set("")
            self._apply_backend_field_state()
        finally:
            self._loading_fields = False

    def _reset_output_pane(self) -> None:
        self.output_cursor = 0
        self.output_text.configure(state=tk.NORMAL)
        self.output_text.delete("1.0", tk.END)
        self.output_text.configure(state=tk.DISABLED)

    def _append_output(self, text: str) -> None:
        if not text:
            return
        self.output_text.configure(state=tk.NORMAL)
        self.output_text.insert(tk.END, text)
        self.output_text.see(tk.END)
        self.output_text.configure(state=tk.DISABLED)

    def _fetch_output(self, reset: bool = False) -> None:
        if self.selection_kind != "instance":
            return
        inst_id = self.selected_instance_id
        if not inst_id:
            return
        cursor = 0 if reset else self.output_cursor

        def work() -> None:
            try:
                self._configure_api_from_fields()
                data = self.api.output(inst_id, cursor)
                self.after(0, lambda: self._apply_output(inst_id, data, reset, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._apply_output(inst_id, None, reset, e))

        threading.Thread(target=work, daemon=True).start()

    def _apply_output(
        self,
        inst_id: str,
        data: dict[str, Any] | None,
        reset: bool,
        err: Exception | None,
    ) -> None:
        if self.selection_kind != "instance" or self.selected_instance_id != inst_id:
            return
        if err is not None:
            return
        assert data is not None
        if reset:
            self._reset_output_pane()
            # When resetting, re-request from 0 already happened; show full text.
        self._append_output(data.get("text") or "")
        self.output_cursor = int(data.get("cursor") or self.output_cursor)

    def start_instance(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                body = self._fields_body()
                result = self.api.start(body)
                self.after(0, lambda: self._after_start(result, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._after_start(None, e))

        threading.Thread(target=work, daemon=True).start()

    def _after_start(self, result: dict[str, Any] | None, err: Exception | None) -> None:
        if err is not None:
            self.log(f"Start error: {err}")
            return
        assert result is not None
        self.selection_kind = "instance"
        self.selected_instance_id = result.get("id")
        self._clear_profile_selection_ui()
        self.log(f"Started instance {self.selected_instance_id} ({result.get('state')}).")
        self.refresh_all()
        self._reset_output_pane()
        self._fetch_output(reset=True)

    def restart_instance(self) -> None:
        inst_id = self.selected_instance_id if self.selection_kind == "instance" else None
        if not inst_id:
            self.log("Select an instance to restart.")
            return

        def work() -> None:
            try:
                self._configure_api_from_fields()
                body = self._fields_body()
                result = self.api.restart(inst_id, body)
                self.after(0, lambda: self._after_restart(result, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._after_restart(None, e))

        threading.Thread(target=work, daemon=True).start()

    def _after_restart(self, result: dict[str, Any] | None, err: Exception | None) -> None:
        if err is not None:
            self.log(f"Restart error: {err}")
            return
        assert result is not None
        self.log(f"Restarted instance {result.get('id')}.")
        self.refresh_all()
        self._fetch_output(reset=False)

    def stop_instance(self) -> None:
        inst_id = self.selected_instance_id if self.selection_kind == "instance" else None
        if not inst_id:
            self.log("Select an instance to stop.")
            return

        def work() -> None:
            try:
                self._configure_api_from_fields()
                result = self.api.stop(inst_id)
                self.after(0, lambda: self._after_stop(result, None))
            except Exception as exc:
                self.after(0, lambda e=exc: self._after_stop(None, e))
        threading.Thread(target=work, daemon=True).start()

    def _after_stop(self, result: dict[str, Any] | None, err: Exception | None) -> None:
        if err is not None:
            self.log(f"Stop error: {err}")
            return
        assert result is not None
        stopped_id = result.get("id")
        self.log(f"Stopped instance {stopped_id}.")
        if self.selection_kind == "instance" and self.selected_instance_id == stopped_id:
            self.selected_instance_id = None
            if self.profiles:
                self._select_profile(self._current_profile_index(), load_fields=True)
        self.refresh_all()

    def _schedule_poll(self) -> None:
        self._poll()
        self._poll_after = self.after(500, self._schedule_poll)

    def _poll(self) -> None:
        def work() -> None:
            try:
                self._configure_api_from_fields()
                instances = self.api.instances()
                starting = any(i.get("state") == "starting" for i in instances)
                out = None
                if self.selection_kind == "instance" and self.selected_instance_id:
                    out = self.api.output(self.selected_instance_id, self.output_cursor)
                self.after(0, lambda: self._apply_poll(instances, out, starting, None))
            except Exception:
                # Quiet during poll; Refresh surfaces connection errors.
                pass

        threading.Thread(target=work, daemon=True).start()

    def _apply_poll(
        self,
        instances: list[dict[str, Any]],
        out: dict[str, Any] | None,
        starting: bool,
        _err: Exception | None,
    ) -> None:
        # Always refresh instance list lightly when something is starting, otherwise keep list in sync too.
        self._update_instance_list(instances)
        if out is not None and self.selection_kind == "instance" and self.selected_instance_id:
            self._append_output(out.get("text") or "")
            self.output_cursor = int(out.get("cursor") or self.output_cursor)
        _ = starting


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
