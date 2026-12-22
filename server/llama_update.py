#!/usr/bin/env python3
"""Download and install official llama.cpp release binaries."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

GITHUB_API = "https://api.github.com/repos/ggml-org/llama.cpp"
GITHUB_RELEASES = f"{GITHUB_API}/releases"
USER_AGENT = "llm-server-manager-llama-update/1.0"

_job_lock = threading.RLock()
_job: dict[str, Any] = {
    "state": "idle",  # idle | running | ok | error
    "tag": "",
    "asset": "",
    "binary": "",
    "message": "",
    "log": "",
    "started_at": 0.0,
    "finished_at": 0.0,
}


def _append_log(line: str) -> None:
    with _job_lock:
        _job["log"] = ((_job.get("log") or "") + line.rstrip() + "\n")[-100_000:]
        _job["message"] = line.strip()


def job_public() -> dict[str, Any]:
    with _job_lock:
        return {
            "state": _job.get("state") or "idle",
            "tag": _job.get("tag") or "",
            "asset": _job.get("asset") or "",
            "binary": _job.get("binary") or "",
            "message": _job.get("message") or "",
            "log": _job.get("log") or "",
            "started_at": _job.get("started_at") or 0,
            "finished_at": _job.get("finished_at") or 0,
        }


WINDOWS_PACKAGE_CHOICES = [
    {"key": "win-cpu-x64", "label": "CPU (win-cpu-x64)"},
    {"key": "win-cuda-12.4-x64", "label": "CUDA 12 (win-cuda-12.4-x64)"},
    {"key": "win-cuda-13.5-x64", "label": "CUDA 13 (win-cuda-13.5-x64)"},
    {"key": "win-vulkan-x64", "label": "Vulkan (win-vulkan-x64)"},
]
MAC_PACKAGE_CHOICES = [
    {"key": "macos-arm64", "label": "macOS Apple Silicon (macos-arm64)"},
    {"key": "macos-x64", "label": "macOS Intel (macos-x64)"},
]
LINUX_PACKAGE_CHOICES = [
    {"key": "ubuntu-x64", "label": "Ubuntu CPU x64 (ubuntu-x64)"},
    {"key": "ubuntu-arm64", "label": "Ubuntu CPU arm64 (ubuntu-arm64)"},
    {"key": "ubuntu-cuda-12.8-x64", "label": "Ubuntu CUDA 12 (ubuntu-cuda-12.8-x64)"},
    {"key": "ubuntu-vulkan-x64", "label": "Ubuntu Vulkan (ubuntu-vulkan-x64)"},
]


def detect_asset_key(override: str = "") -> str:
    raw = (override or "").strip()
    if raw:
        return raw
    system = sys.platform
    machine = platform.machine().lower()
    if system == "darwin":
        if machine in ("arm64", "aarch64"):
            return "macos-arm64"
        return "macos-x64"
    if system == "win32":
        if machine in ("arm64", "aarch64"):
            return "win-cpu-arm64"
        return "win-cpu-x64"
    if machine in ("arm64", "aarch64"):
        return "ubuntu-arm64"
    return "ubuntu-x64"


def package_choices_for_asset(asset_key: str = "") -> list[dict[str, str]]:
    key = (asset_key or detect_asset_key()).strip().lower()
    if key.startswith("win-") or (sys.platform == "win32" and not key.startswith(("macos-", "ubuntu-"))):
        return [dict(item) for item in WINDOWS_PACKAGE_CHOICES]
    if key.startswith("macos-") or sys.platform == "darwin":
        return [dict(item) for item in MAC_PACKAGE_CHOICES]
    return [dict(item) for item in LINUX_PACKAGE_CHOICES]


def is_windows_cuda_asset(asset_key: str) -> bool:
    key = (asset_key or "").strip().lower()
    return key.startswith("win-cuda-")


def default_install_dir(here: Path) -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "llamacpp" / "bin"
    # Prefer the existing Mac layout used by this project when present.
    mac_docs = Path.home() / "Documents" / "llamacpp" / "bin"
    if mac_docs.parent.exists():
        return mac_docs
    return here / "llama_bin"


def resolve_update_settings(config: dict[str, Any], here: Path) -> dict[str, Any]:
    llama = config.get("llama") if isinstance(config.get("llama"), dict) else {}
    update = llama.get("update") if isinstance(llama.get("update"), dict) else {}
    enabled = update.get("enabled")
    if enabled is None:
        enabled = True
    install_dir = str(update.get("install_dir") or default_install_dir(here)).strip()
    asset = detect_asset_key(str(update.get("asset") or ""))
    keep_versions = int(update.get("keep_versions") or 3)
    keep_versions = max(1, min(keep_versions, 20))
    return {
        "enabled": bool(enabled),
        "install_dir": install_dir,
        "asset": asset,
        "keep_versions": keep_versions,
        "current_pointer": str(Path(install_dir) / "current"),
    }


def _http_json(url: str, timeout: int = 60) -> Any:
    req = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_download(url: str, dest: Path, timeout: int = 1800, on_progress: Callable[[int], None] | None = None) -> None:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
        total = 0
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
            if on_progress and total % (5 * 1024 * 1024) < len(chunk):
                on_progress(total)


def list_releases(limit: int = 15) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 30))
    data = _http_json(f"{GITHUB_RELEASES}?per_page={limit}", timeout=45)
    if not isinstance(data, list):
        raise ValueError("Unexpected GitHub releases response")
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            continue
        assets = []
        for asset in item.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if name and url:
                assets.append({"name": name, "url": url, "size": int(asset.get("size") or 0)})
        out.append(
            {
                "tag": tag,
                "name": str(item.get("name") or tag),
                "published_at": str(item.get("published_at") or ""),
                "prerelease": bool(item.get("prerelease")),
                "assets": assets,
            }
        )
    return out


def _is_archive_name(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(".zip") or lower.endswith(".tar.gz") or lower.endswith(".tgz")


def find_asset(release: dict[str, Any], asset_key: str) -> dict[str, str]:
    tag = release["tag"]
    prefix = f"llama-{tag}-bin-{asset_key}"
    candidates = []
    for asset in release.get("assets") or []:
        name = asset["name"]
        if name.startswith(prefix) and _is_archive_name(name):
            candidates.append(asset)
    if not candidates:
        # Fall back to substring match for slightly different naming.
        needle = f"bin-{asset_key}"
        for asset in release.get("assets") or []:
            name = asset["name"]
            if needle in name and name.startswith("llama-") and _is_archive_name(name):
                candidates.append(asset)
    if not candidates:
        available = ", ".join(a["name"] for a in (release.get("assets") or [])[:12])
        raise ValueError(f"No asset matching '{asset_key}' in {tag}. Examples: {available}")
    # Prefer exact prefix match order already collected.
    return candidates[0]


def find_runtime_asset(release: dict[str, Any], asset_key: str) -> dict[str, str] | None:
    """Return the paired CUDA runtime archive for Windows CUDA builds, if present."""
    if not is_windows_cuda_asset(asset_key):
        return None
    needle = f"bin-{asset_key}"
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().startswith("cudart-") and needle in name and _is_archive_name(name):
            return asset
    return None


def release_has_binary_asset(release: dict[str, Any], asset_key: str) -> bool:
    try:
        find_asset(release, asset_key)
        return True
    except ValueError:
        return False


def probe_binary_version(binary: str) -> dict[str, Any]:
    binary = (binary or "").strip()
    result: dict[str, Any] = {"binary": binary, "exists": False, "version": "", "error": ""}
    if not binary:
        result["error"] = "No llama binary configured"
        return result
    path = Path(binary).expanduser()
    if path.exists() and path.is_file():
        result["exists"] = True
        cmd = [str(path)]
    else:
        # Bare command name on PATH.
        cmd = [binary]
        result["exists"] = shutil.which(binary) is not None
    if not result["exists"]:
        result["error"] = "Binary not found"
        return result
    try:
        proc = subprocess.run(
            [*cmd, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        text = ((proc.stdout or "") + (proc.stderr or "")).strip()
        result["version"] = text.splitlines()[0] if text else ""
        if proc.returncode != 0 and not result["version"]:
            result["error"] = f"Exit code {proc.returncode}"
    except Exception as exc:
        result["error"] = str(exc)
    return result


def current_installed_binary(settings: dict[str, Any]) -> str:
    pointer = Path(settings["current_pointer"])
    if pointer.exists():
        # Symlink/junction: follow to the real binary.
        if pointer.is_symlink():
            try:
                target = pointer.resolve(strict=False)
                if target.exists() and target.is_file():
                    return str(target)
            except OSError:
                pass
        # Windows uses a plain text pointer file (path to the .exe).
        # Must not treat that file itself as the binary — executing it
        # raises WinError 193 ("not a valid Win32 application").
        if pointer.is_file():
            try:
                pointer_text = pointer.read_text(encoding="utf-8").strip()
                if pointer_text:
                    target = Path(pointer_text).expanduser()
                    if target.exists() and target.is_file():
                        return str(target)
            except OSError:
                pass
    install_dir = Path(settings["install_dir"])
    if not install_dir.exists():
        return ""
    # Newest version folder with llama-server.
    versions = sorted([folder for folder in install_dir.iterdir() if folder.is_dir()], reverse=True)
    exe_names = ("llama-server.exe", "llama-server")
    for folder in versions:
        for name in exe_names:
            candidate = folder / name
            if candidate.exists():
                return str(candidate)
            # Some archives nest one directory.
            for child in folder.iterdir() if folder.is_dir() else []:
                nested = child / name
                if nested.exists():
                    return str(nested)
    return ""

def _extract_archive(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip" or archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(dest)
        return
    if archive.name.endswith(".tar.gz") or archive.suffixes[-2:] == [".tar", ".gz"]:
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(dest)
        return
    raise ValueError(f"Unsupported archive format: {archive.name}")


def _find_server_binary(root: Path) -> Path:
    names = {"llama-server.exe", "llama-server"}
    matches: list[Path] = []
    for path in root.rglob("*"):
        if path.is_file() and path.name in names:
            matches.append(path)
    if not matches:
        raise ValueError(f"llama-server not found inside extracted archive at {root}")
    # Prefer shallowest path.
    matches.sort(key=lambda p: len(p.parts))
    return matches[0]


def _set_current_pointer(pointer: Path, binary: Path) -> None:
    pointer.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        if pointer.exists() or pointer.is_symlink():
            pointer.unlink()
        pointer.symlink_to(binary)
        return
    # Windows: write a small pointer file (symlinks often need admin).
    pointer.write_text(str(binary), encoding="utf-8")


def _prune_old_versions(install_dir: Path, keep: int, current_tag: str) -> None:
    if not install_dir.exists():
        return
    dirs = [p for p in install_dir.iterdir() if p.is_dir()]
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    kept = 0
    for folder in dirs:
        if folder.name == current_tag or kept < keep:
            kept += 1
            continue
        shutil.rmtree(folder, ignore_errors=True)


def _active_llama_instances(instances: dict[str, dict[str, Any]], lock: threading.RLock) -> list[str]:
    active = []
    with lock:
        for inst in instances.values():
            if inst.get("backend") != "llama.cpp":
                continue
            if inst.get("state") in ("starting", "ready"):
                active.append(str(inst.get("id")))
    return active


def tag_from_asset_filename(name: str) -> str:
    """Parse tag from names like llama-b13171-bin-macos-arm64.tar.gz."""
    import re

    match = re.match(r"llama-([^/\\]+?)-bin-", Path(name).name)
    return match.group(1) if match else ""


def resolve_release(tag: str, asset_key: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Return (release, asset) for tag ('latest' or exact) and platform asset key."""
    requested = (tag or "latest").strip() or "latest"
    asset_key = (asset_key or "").strip()
    if not asset_key:
        raise ValueError("asset key is required")
    releases = list_releases(20)
    if not releases:
        raise ValueError("No GitHub releases found")
    if requested.lower() == "latest":
        release = next((r for r in releases if release_has_binary_asset(r, asset_key)), None)
        if release is None:
            raise ValueError(
                f"No recent GitHub release has a binary matching '{asset_key}'"
            )
    else:
        release = next((r for r in releases if r["tag"] == requested), None)
        if release is None:
            try:
                item = _http_json(f"{GITHUB_RELEASES}/tags/{requested}", timeout=45)
                assets = [
                    {
                        "name": str(a.get("name") or ""),
                        "url": str(a.get("browser_download_url") or ""),
                        "size": int(a.get("size") or 0),
                    }
                    for a in (item.get("assets") or [])
                    if isinstance(a, dict)
                ]
                release = {
                    "tag": str(item.get("tag_name") or requested),
                    "name": str(item.get("name") or requested),
                    "published_at": str(item.get("published_at") or ""),
                    "prerelease": bool(item.get("prerelease")),
                    "assets": assets,
                }
            except Exception as exc:
                raise ValueError(f"Release '{requested}' not found") from exc
    assert release is not None
    asset = find_asset(release, asset_key)
    return release, asset


def download_release_asset(
    tag: str,
    asset_key: str,
    dest_dir: Path,
    on_progress: Callable[[int], None] | None = None,
) -> tuple[str, Path, dict[str, str]]:
    """Download a release asset to dest_dir. Returns (tag_name, archive_path, asset)."""
    release, asset = resolve_release(tag, asset_key)
    tag_name = str(release["tag"])
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / asset["name"]
    if archive.exists():
        archive.unlink()
    _http_download(asset["url"], archive, on_progress=on_progress)
    return tag_name, archive, asset


def download_release_bundle(
    tag: str,
    asset_key: str,
    dest_dir: Path,
    on_progress: Callable[[int], None] | None = None,
) -> tuple[str, Path, dict[str, str], Path | None, dict[str, str] | None]:
    """Download the main binary archive and optional CUDA runtime archive."""
    release, asset = resolve_release(tag, asset_key)
    tag_name = str(release["tag"])
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / asset["name"]
    if archive.exists():
        archive.unlink()
    _http_download(asset["url"], archive, on_progress=on_progress)
    runtime_asset = find_runtime_asset(release, asset_key)
    runtime_archive: Path | None = None
    if runtime_asset:
        runtime_archive = dest_dir / runtime_asset["name"]
        if runtime_archive.exists():
            runtime_archive.unlink()
        _http_download(runtime_asset["url"], runtime_archive, on_progress=on_progress)
    elif is_windows_cuda_asset(asset_key):
        raise ValueError(
            f"CUDA runtime archive missing for '{asset_key}' in {tag_name}"
        )
    return tag_name, archive, asset, runtime_archive, runtime_asset


def install_local_archive(
    *,
    archive: Path,
    settings: dict[str, Any],
    tag_name: str,
    asset_name: str = "",
    delete_archive: bool = True,
    on_binary_installed: Callable[[str, str], None] | None = None,
) -> Path:
    """Extract archive into install_dir/<tag> and update the current pointer."""
    archive = Path(archive)
    if not archive.is_file():
        raise ValueError(f"Archive not found: {archive}")
    tag_name = (tag_name or "").strip() or tag_from_asset_filename(archive.name)
    if not tag_name:
        raise ValueError("tag is required (could not infer from filename)")
    asset_name = (asset_name or archive.name).strip()
    install_dir = Path(settings["install_dir"]).expanduser()
    install_dir.mkdir(parents=True, exist_ok=True)
    version_dir = install_dir / tag_name
    if version_dir.exists():
        _append_log(f"Removing existing folder {version_dir}")
        shutil.rmtree(version_dir)
    version_dir.mkdir(parents=True, exist_ok=True)

    _append_log(f"Extracting {asset_name or archive.name}")
    extract_dir = version_dir / "_extract"
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        _extract_archive(archive, extract_dir)
        binary = _find_server_binary(extract_dir)
        final_binary = version_dir / binary.name
        top_entries = list(extract_dir.iterdir())
        if len(top_entries) == 1 and top_entries[0].is_dir():
            src_root = top_entries[0]
        else:
            src_root = extract_dir
        for item in src_root.iterdir():
            target = version_dir / item.name
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.move(str(item), str(target))
        if not final_binary.exists():
            final_binary = _find_server_binary(version_dir)
        if sys.platform != "win32":
            try:
                final_binary.chmod(final_binary.stat().st_mode | 0o111)
            except OSError:
                pass
        _set_current_pointer(Path(settings["current_pointer"]), final_binary)
        _prune_old_versions(install_dir, settings["keep_versions"], tag_name)
        version_info = probe_binary_version(str(final_binary))
        _append_log(f"Installed binary: {final_binary}")
        if version_info.get("version"):
            _append_log(f"Version: {version_info['version']}")
        if on_binary_installed:
            on_binary_installed(str(final_binary), tag_name)
        return final_binary
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)
        if delete_archive and archive.exists():
            try:
                archive.unlink()
            except OSError:
                pass


def extract_runtime_archive(archive: Path, version_dir: Path, delete_archive: bool = True) -> None:
    """Extract CUDA runtime DLLs into an already installed version folder."""
    archive = Path(archive)
    version_dir = Path(version_dir)
    if not archive.is_file():
        raise ValueError(f"Runtime archive not found: {archive}")
    if not version_dir.is_dir():
        raise ValueError(f"Install folder not found for runtime extract: {version_dir}")
    extract_dir = version_dir / "_runtime"
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        _append_log(f"Extracting CUDA runtime {archive.name}")
        _extract_archive(archive, extract_dir)
        top_entries = list(extract_dir.iterdir())
        src_root = top_entries[0] if len(top_entries) == 1 and top_entries[0].is_dir() else extract_dir
        copied = 0
        for item in src_root.rglob("*"):
            if not item.is_file():
                continue
            target = version_dir / item.name
            if target.exists():
                target.unlink()
            shutil.copy2(item, target)
            copied += 1
        if copied <= 0:
            raise ValueError(f"No runtime files found in {archive.name}")
        _append_log(f"Installed {copied} CUDA runtime file(s) into {version_dir}")
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)
        if delete_archive and archive.exists():
            try:
                archive.unlink()
            except OSError:
                pass


def _begin_job(tag: str, asset: str, message: str) -> None:
    with _job_lock:
        if _job.get("state") == "running":
            raise RuntimeError("A llama.cpp update is already running")
        _job.update(
            {
                "state": "running",
                "tag": tag,
                "asset": asset,
                "binary": "",
                "message": message,
                "log": "",
                "started_at": time.time(),
                "finished_at": 0.0,
            }
        )


def _finish_job_ok(binary: Path, tag_name: str) -> None:
    with _job_lock:
        _job["state"] = "ok"
        _job["binary"] = str(binary)
        _job["tag"] = tag_name
        _job["finished_at"] = time.time()
        _job["message"] = f"Installed {tag_name}"
    _append_log("Update finished successfully")


def _finish_job_error(exc: BaseException) -> None:
    _append_log(f"ERROR: {exc}")
    with _job_lock:
        _job["state"] = "error"
        _job["finished_at"] = time.time()
        _job["message"] = str(exc)


def start_update_job(
    *,
    tag: str,
    config: dict[str, Any],
    here: Path,
    instances: dict[str, dict[str, Any]],
    instances_lock: threading.RLock,
    on_binary_installed: Callable[[str, str], None] | None = None,
    asset_override: str = "",
) -> dict[str, Any]:
    settings = resolve_update_settings(config, here)
    if (asset_override or "").strip():
        settings["asset"] = asset_override.strip()
    if not settings["enabled"]:
        raise ValueError("llama.cpp updates are disabled in config")

    active = _active_llama_instances(instances, instances_lock)
    if active:
        raise ValueError(
            "Stop all running llama.cpp instances before updating "
            f"(active: {', '.join(active)})"
        )

    requested = (tag or "latest").strip() or "latest"
    _begin_job(requested, settings["asset"], "Starting update")

    def worker() -> None:
        archive: Path | None = None
        runtime_archive: Path | None = None
        try:
            _append_log(f"Resolving release '{requested}' for asset '{settings['asset']}'")

            def progress(n: int) -> None:
                _append_log(f"Downloaded {n // (1024 * 1024)} MiB...")

            tag_name, archive, asset, runtime_archive, runtime_asset = download_release_bundle(
                requested,
                settings["asset"],
                Path(settings["install_dir"]).expanduser(),
                on_progress=progress,
            )
            with _job_lock:
                _job["tag"] = tag_name
                _job["asset"] = asset["name"]
            _append_log(f"Selected {asset['name']} ({asset.get('size', 0)} bytes)")
            if runtime_asset:
                _append_log(
                    f"Selected runtime {runtime_asset['name']} ({runtime_asset.get('size', 0)} bytes)"
                )
            _append_log("Download complete; extracting")
            final_binary = install_local_archive(
                archive=archive,
                settings=settings,
                tag_name=tag_name,
                asset_name=asset["name"],
                delete_archive=True,
                on_binary_installed=on_binary_installed,
            )
            archive = None
            if runtime_archive is not None:
                extract_runtime_archive(runtime_archive, final_binary.parent, delete_archive=True)
                runtime_archive = None
            _finish_job_ok(final_binary, tag_name)
        except Exception as exc:
            _finish_job_error(exc)
            for leftover in (archive, runtime_archive):
                if leftover and leftover.exists():
                    try:
                        leftover.unlink()
                    except OSError:
                        pass

    threading.Thread(target=worker, daemon=True).start()
    return job_public()


def start_install_archive_job(
    *,
    archive_path: Path,
    tag: str,
    asset_name: str,
    config: dict[str, Any],
    here: Path,
    instances: dict[str, dict[str, Any]],
    instances_lock: threading.RLock,
    on_binary_installed: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Install a pre-uploaded archive (proxy download from another PC)."""
    settings = resolve_update_settings(config, here)
    if not settings["enabled"]:
        raise ValueError("llama.cpp updates are disabled in config")

    active = _active_llama_instances(instances, instances_lock)
    if active:
        raise ValueError(
            "Stop all running llama.cpp instances before updating "
            f"(active: {', '.join(active)})"
        )

    archive_path = Path(archive_path)
    if not archive_path.is_file():
        raise ValueError(f"Uploaded archive missing: {archive_path}")
    tag_name = (tag or "").strip() or tag_from_asset_filename(asset_name or archive_path.name)
    if not tag_name:
        raise ValueError("tag is required for uploaded archive install")
    _begin_job(tag_name, asset_name or archive_path.name, "Installing uploaded archive")

    def worker() -> None:
        try:
            _append_log(f"Installing uploaded archive {archive_path.name} as {tag_name}")
            final_binary = install_local_archive(
                archive=archive_path,
                settings=settings,
                tag_name=tag_name,
                asset_name=asset_name or archive_path.name,
                delete_archive=True,
                on_binary_installed=on_binary_installed,
            )
            _finish_job_ok(final_binary, tag_name)
        except Exception as exc:
            _finish_job_error(exc)
            if archive_path.exists():
                try:
                    archive_path.unlink()
                except OSError:
                    pass

    threading.Thread(target=worker, daemon=True).start()
    return job_public()


def install_runtime_archive_now(
    archive_path: Path,
    tag: str,
    config: dict[str, Any],
    here: Path,
) -> dict[str, Any]:
    """Extract an uploaded CUDA runtime archive into install_dir/<tag>."""
    settings = resolve_update_settings(config, here)
    archive_path = Path(archive_path)
    tag_name = (tag or "").strip()
    if not tag_name:
        raise ValueError("tag is required for runtime install")
    version_dir = Path(settings["install_dir"]).expanduser() / tag_name
    extract_runtime_archive(archive_path, version_dir, delete_archive=True)
    return {"ok": True, "tag": tag_name, "install_dir": str(version_dir)}
