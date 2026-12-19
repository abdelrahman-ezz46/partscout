"""Bundled model runtime: downloads the model (and, from source, the llama.cpp
engine) on first run, then starts and supervises `llama-server`.

The page polls /api/setup to show progress, so first launch is a progress bar,
not a silent wait.
"""

from __future__ import annotations

import asyncio
import hashlib
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from . import paths

# Pinned llama.cpp build (https://github.com/ggml-org/llama.cpp/releases/tag/b13400).
LLAMA_TAG = "b13400"
LLAMA_BUILDS = {
    "windows-x64": (f"llama-{LLAMA_TAG}-bin-win-cpu-x64.zip",
                    "b512ab4eeadbe20b5f6702d7495b72baeb081cbd82b0dd8247167675be0c187e"),
    "macos-arm64": (f"llama-{LLAMA_TAG}-bin-macos-arm64.tar.gz",
                    "bad3ea3f25756ce25e9fe2f079d9f9f90bff870cd245817a4c0b1b7788a3b401"),
    "linux-x64": (f"llama-{LLAMA_TAG}-bin-ubuntu-x64.tar.gz",
                  "54e6567e1b9026cb2f1d949a13060e035bc737ed6191d8ec80be4ea38221e277"),
}
LLAMA_URL = "https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{name}"

IS_WINDOWS = sys.platform == "win32"
SERVER_EXE = "llama-server.exe" if IS_WINDOWS else "llama-server"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW


def current_target() -> Optional[str]:
    machine = platform.machine().lower()
    if IS_WINDOWS and machine in ("amd64", "x86_64"):
        return "windows-x64"
    if sys.platform == "darwin" and machine in ("arm64", "aarch64"):
        return "macos-arm64"
    if sys.platform.startswith("linux") and machine in ("x86_64", "amd64"):
        return "linux-x64"
    return None


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


def free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free port")


def sha256_file(path: Path, on_progress: Optional[Callable[[int], None]] = None) -> str:
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as f:
        while True:
            block = f.read(8 << 20)
            if not block:
                break
            h.update(block)
            done += len(block)
            if on_progress:
                on_progress(done)
    return h.hexdigest()


def has_flag(help_text: str, flag: str) -> bool:
    return re.search(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])", help_text) is not None


class DownloadError(Exception):
    pass


async def download_file(
    url: str,
    dest: Path,
    size: Optional[int] = None,
    sha256: Optional[str] = None,
    on_progress: Optional[Callable[[int, Optional[int], float], None]] = None,
    on_verify: Optional[Callable[[int], None]] = None,
    attempts: int = 8,
) -> Path:
    """Download with resume (HTTP Range), retries and sha256 check.
    The file is written to <dest>.part and renamed only after it verifies."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    if size:
        have = part.stat().st_size if part.exists() else 0
        need = size - have + 100 * 1024 * 1024
        free = shutil.disk_usage(dest.parent).free
        if free < need:
            raise DownloadError(
                f"Not enough free disk space in {dest.parent}: need {human(need)}, have {human(free)}."
            )

    timeout = httpx.Timeout(connect=20, read=60, write=60, pool=20)
    last_err: Optional[Exception] = None
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout,
                                 headers={"User-Agent": "PartScout/1.0"}) as client:
        for attempt in range(1, attempts + 1):
            have = part.stat().st_size if part.exists() else 0
            if size and have > size:
                part.unlink()
                have = 0
            if size and have == size:
                break
            headers = {"Range": f"bytes={have}-"} if have else {}
            try:
                async with client.stream("GET", url, headers=headers) as r:
                    if r.status_code == 416 and have:
                        break  # already complete
                    r.raise_for_status()
                    resumed = have > 0 and r.status_code == 206
                    if not resumed:
                        have = 0
                    total = size or (int(r.headers["content-length"]) + have
                                     if r.headers.get("content-length") else None)
                    t0, b0 = time.monotonic(), have
                    with open(part, "ab" if resumed else "wb") as f:
                        async for chunk in r.aiter_bytes(1 << 20):
                            f.write(chunk)
                            have += len(chunk)
                            if on_progress:
                                dt = time.monotonic() - t0
                                on_progress(have, total, (have - b0) / dt if dt > 0.5 else 0.0)
                if not size or have >= size:
                    break
            except (httpx.HTTPError, OSError) as e:
                last_err = e
                await asyncio.sleep(min(30, 2 ** attempt))
        else:
            raise DownloadError(f"Download failed after {attempts} tries: {last_err}")

    if size and part.stat().st_size != size:
        raise DownloadError(f"Downloaded size {part.stat().st_size} != expected {size}: {last_err}")
    if sha256:
        digest = await asyncio.to_thread(sha256_file, part, on_verify)
        if digest.lower() != sha256.lower():
            part.unlink()
            raise DownloadError("Checksum mismatch (the file was corrupted in transit). Start again to retry.")
    part.replace(dest)
    return dest


def _extract(archive: Path, dest: Path) -> None:
    """Unpack a llama.cpp release so llama-server ends up directly in dest."""
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
    else:
        with tarfile.open(archive) as t:
            if hasattr(tarfile, "data_filter"):
                t.extractall(tmp, filter="data")
            else:
                t.extractall(tmp)
    found = next((p.parent for p in tmp.rglob(SERVER_EXE)), None)
    if not found:
        shutil.rmtree(tmp)
        raise DownloadError(f"{SERVER_EXE} not found in {archive.name}")
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(str(found), str(dest))
    shutil.rmtree(tmp, ignore_errors=True)
    if not IS_WINDOWS:
        (dest / SERVER_EXE).chmod(0o755)


async def fetch_llama(dest: Path, target: Optional[str] = None,
                      on_progress: Optional[Callable[[int, Optional[int], float], None]] = None) -> Path:
    target = target or current_target()
    if target not in LLAMA_BUILDS:
        raise DownloadError(
            f"No prebuilt llama.cpp engine for this computer ({sys.platform}/{platform.machine()}). "
            f"Put a llama-server build in {dest} by hand."
        )
    name, sha = LLAMA_BUILDS[target]
    archive = dest.parent / name
    await download_file(LLAMA_URL.format(tag=LLAMA_TAG, name=name), archive, sha256=sha, on_progress=on_progress)
    _extract(archive, dest)
    archive.unlink(missing_ok=True)
    return dest / SERVER_EXE


def _windows_kill_with_parent(proc: subprocess.Popen) -> Any:
    """Put the child in a job object that is closed (killing the child) when we exit."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = k32.CreateJobObjectW(None, None)
    info = EXTENDED()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    k32.AssignProcessToJobObject(job, int(proc._handle))  # type: ignore[attr-defined]
    return job


class RuntimeManager:
    """Owns the model file and the llama-server process."""

    def __init__(self, cfg: dict, models_dir: Optional[Path] = None, llama_dir: Optional[Path] = None,
                 log: Callable[[str], None] = print):
        self.cfg = cfg
        self.model = cfg["model"]
        self.models_dir = models_dir or paths.MODELS_DIR
        self.llama_dir = llama_dir or paths.LLAMA_DIR
        self.model_path = self.models_dir / self.model["file"]
        self.alias = self.model.get("alias") or self.model["file"].rsplit(".", 1)[0]
        self.port = free_port(int(cfg.get("port", 8081)))
        self.ctx = int(cfg.get("context_size", 8192))
        self.proc: Optional[subprocess.Popen] = None
        self._job = None
        self._log_file = None
        self._task: Optional[asyncio.Task] = None
        self._log = log
        self._last_print = 0.0
        self.status: dict[str, Any] = {"state": "idle", "message": "", "model": self.model.get("name", self.alias)}

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def ready(self) -> bool:
        return self.status["state"] == "ready" and self.proc is not None and self.proc.poll() is None

    def _set(self, state: str, message: str = "", **extra: Any) -> None:
        self.status = {"state": state, "message": message, "model": self.model.get("name", self.alias), **extra}

    def _progress_printer(self, label: str, state: str):
        def cb(done: int, total: Optional[int], speed: float) -> None:
            pct = done / total * 100 if total else None
            eta = (total - done) / speed if total and speed > 0 else None
            self._set(state, label, downloaded=done, total=total, speed=speed, eta=eta)
            now = time.monotonic()
            if now - self._last_print > 2 or (total and done >= total):
                self._last_print = now
                tail = f"{pct:5.1f}%  " if pct is not None else ""
                self._log(f"  {label}: {tail}{human(done)}" + (f" / {human(total)}" if total else "")
                          + (f"  {human(speed)}/s" if speed else ""))
        return cb

    # ------------------------------------------------------------ lifecycle

    def start(self) -> asyncio.Task:
        """Start setup once; later calls return the same task (use retry() after an error)."""
        if self._task is None:
            self._task = asyncio.create_task(self._run())
        return self._task

    async def wait_ready(self, timeout: float = 3600) -> bool:
        task = self.start()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout)
        except asyncio.TimeoutError:
            return False
        return self.ready

    async def _run(self) -> None:
        try:
            self._set("checking", "Checking files…")
            server = self.llama_dir / SERVER_EXE
            if not server.exists():
                self._log("Downloading the llama.cpp engine (one time)…")
                await fetch_llama(self.llama_dir, on_progress=self._progress_printer(
                    "Downloading the AI engine", "downloading_engine"))
            await self._ensure_model()
            await self._start_server()
        except Exception as e:  # shown in the page with a Retry button
            self._set("error", str(e))
            self._log(f"ERROR: {e}")

    async def _ensure_model(self) -> None:
        mp, size, sha = self.model_path, self.model.get("size"), self.model.get("sha256")
        marker = mp.with_name(mp.name + ".verified")
        if mp.exists() and (not size or mp.stat().st_size == size):
            if not sha or (marker.exists() and marker.read_text().strip() == sha):
                return
            self._set("verifying", "Checking the model file…", downloaded=0, total=size)
            digest = await asyncio.to_thread(sha256_file, mp)
            if digest == sha:
                marker.write_text(sha)
                return
            self._log("Model file is damaged, downloading it again.")
            mp.unlink()
        elif mp.exists():  # wrong size: treat as a partial download
            mp.replace(mp.with_name(mp.name + ".part"))

        self._log(f"Downloading the AI model {self.model.get('name', mp.name)} (one time, {human(size or 0)})…")
        await download_file(
            self.model["url"], mp, size=size, sha256=sha,
            on_progress=self._progress_printer("Downloading the AI model", "downloading"),
            on_verify=lambda done: self._set("verifying", "Checking the download…", downloaded=done, total=size),
        )
        if sha:
            marker.write_text(sha)
        self._log("Model downloaded and verified.")

    def _server_flags(self) -> str:
        try:
            out = subprocess.run([str(self.llama_dir / SERVER_EXE), "--help"], capture_output=True, text=True,
                                 timeout=60, cwd=self.llama_dir, creationflags=NO_WINDOW,
                                 encoding="utf-8", errors="replace")
            return (out.stdout or "") + (out.stderr or "")
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError(f"The AI engine (llama-server) can't run on this computer: {e}") from e

    async def _start_server(self) -> None:
        help_text = await asyncio.to_thread(self._server_flags)
        base = [str(self.llama_dir / SERVER_EXE), "-m", str(self.model_path),
                "--host", "127.0.0.1", "--port", str(self.port), "-c", str(self.ctx)]
        for flag, extra in (("--alias", [self.alias]), ("--jinja", []), ("--no-webui", [])):
            if has_flag(help_text, flag):
                base += [flag, *extra]
        cpu_only = ["--device", "none"] if has_flag(help_text, "--device") else ["-ngl", "0"]

        for attempt, flags in enumerate((base, base + cpu_only)):
            self._set("starting", "Loading the model into memory…" if attempt == 0
                      else "Retrying on the CPU only…")
            self._log("Starting the AI engine…" if attempt == 0 else "GPU start failed, retrying on the CPU…")
            if await self._launch_and_wait(flags):
                self._set("ready", "Ready")
                self._log(f"AI model ready ({self.alias}).")
                return
        raise RuntimeError(f"The AI engine failed to start. Details: {self._log_tail()}")

    async def _launch_and_wait(self, cmd: list[str]) -> bool:
        self.stop()
        paths.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._log_file = open(paths.LOG_DIR / "llama-server.log", "wb")
        self.proc = subprocess.Popen(cmd, cwd=self.llama_dir, stdout=self._log_file, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if IS_WINDOWS:
            try:
                self._job = _windows_kill_with_parent(self.proc)
            except Exception as e:  # not fatal: we still stop it on normal exit
                self._log(f"(note: couldn't tie the engine to this window: {e})")
        deadline = time.monotonic() + float(self.cfg.get("load_timeout_seconds", 600))
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    return False
                try:
                    r = await client.get(f"http://127.0.0.1:{self.port}/health")
                    if r.status_code == 200:
                        return True
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        return False

    def _log_tail(self, n: int = 12) -> str:
        try:
            lines = (paths.LOG_DIR / "llama-server.log").read_text(errors="replace").strip().splitlines()
            return " | ".join(lines[-n:])[-1500:]
        except OSError:
            return "no log"

    def retry(self) -> None:
        if self.status["state"] == "error":
            self._task = None
            self.start()

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        if self._log_file:
            self._log_file.close()
            self._log_file = None
