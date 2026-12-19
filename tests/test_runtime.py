"""Runtime tests: resumable download, checksum, engine start with GPU->CPU fallback."""

import asyncio
import hashlib
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app import paths
from app.runtime import DownloadError, RuntimeManager, download_file, has_flag

DATA = os.urandom(3 * 1024 * 1024 + 123)
SHA = hashlib.sha256(DATA).hexdigest()


class FileServer(BaseHTTPRequestHandler):
    """Serves DATA with Range support; the first full request is cut off halfway."""
    cut_first = True
    requests = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        rng = self.headers.get("Range")
        FileServer.requests.append(rng)
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        body = DATA[start:]
        self.send_response(206 if rng else 200)
        self.send_header("Content-Length", str(len(body)))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
        self.end_headers()
        if FileServer.cut_first and not rng:
            FileServer.cut_first = False
            self.wfile.write(body[: len(body) // 2])
            self.wfile.flush()
            self.connection.shutdown(2)  # simulate a dropped connection
            return
        self.wfile.write(body)


@pytest.fixture(scope="module")
def file_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FileServer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/model.gguf"
    srv.shutdown()


def test_download_resumes_after_drop(tmp_path, file_url):
    FileServer.cut_first, FileServer.requests = True, []
    seen = []
    out = asyncio.run(download_file(file_url, tmp_path / "m.gguf", size=len(DATA), sha256=SHA,
                                    on_progress=lambda d, t, s: seen.append(d)))
    assert out.read_bytes() == DATA
    assert FileServer.requests[0] is None and FileServer.requests[-1].startswith("bytes=")  # resumed
    assert not (tmp_path / "m.gguf.part").exists()
    assert seen[-1] == len(DATA)


def test_download_checksum_mismatch(tmp_path, file_url):
    FileServer.cut_first = False
    with pytest.raises(DownloadError, match="Checksum"):
        asyncio.run(download_file(file_url, tmp_path / "bad.gguf", size=len(DATA), sha256="0" * 64, attempts=2))
    assert not (tmp_path / "bad.gguf").exists()


def test_download_needs_disk_space(tmp_path, file_url):
    with pytest.raises(DownloadError, match="disk space"):
        asyncio.run(download_file(file_url, tmp_path / "x.gguf", size=10**15))


def test_has_flag():
    h = "--device <dev>\n--device-draft <dev>\n--no-webui\n--alias STRING"
    assert has_flag(h, "--device") and has_flag(h, "--alias") and not has_flag(h, "--jinja")
    assert not has_flag("--device-draft", "--device")


def _fake_engine(llama_dir: Path) -> None:
    llama_dir.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).with_name("fake_llama_server.py")
    exe = llama_dir / "llama-server"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} {script} \"$@\"\n")
    exe.chmod(0o755)


@pytest.mark.skipif(sys.platform == "win32", reason="fake engine is a shell script")
@pytest.mark.parametrize("fail_gpu", ["0", "1"])
def test_runtime_end_to_end(tmp_path, file_url, monkeypatch, fail_gpu):
    FileServer.cut_first = False
    monkeypatch.setattr(paths, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setenv("FAKE_LLAMA_FAIL_GPU", fail_gpu)
    _fake_engine(tmp_path / "llama")
    cfg = {"model": {"name": "Test", "alias": "test-model", "file": "m.gguf", "url": file_url,
                     "size": len(DATA), "sha256": SHA}, "port": 0}
    rt = RuntimeManager(cfg, models_dir=tmp_path / "models", llama_dir=tmp_path / "llama", log=lambda m: None)

    async def go():
        ok = await rt.wait_ready(60)
        assert ok, rt.status
        assert (tmp_path / "models" / "m.gguf.verified").read_text() == SHA
        rt.stop()

    asyncio.run(go())
    log = (tmp_path / "logs" / "llama-server.log").read_text()
    assert f"cpu={'True' if fail_gpu == '1' else 'False'}" in log
