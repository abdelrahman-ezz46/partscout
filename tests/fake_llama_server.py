"""Stand-in for llama.cpp's llama-server, for offline tests of the runtime.

Understands: --help, -m, --port, and FAKE_LLAMA_FAIL_GPU=1 (exit unless --device none / -ngl 0).
Serves /health and /v1/chat/completions (plain and streaming).
"""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HELP = """usage: llama-server [options]
-m,    --model FNAME
       --host HOST
       --port PORT
-c,    --ctx-size N
-ngl,  --n-gpu-layers N
       --device <dev1,dev2,..>
       --alias STRING
       --jinja
       --no-webui
"""


def plan_for(text: str) -> dict:
    last = text.rsplit("USER:", 1)[-1].lower()
    if "hi," in last or "what can you do" in last or "hello" in last:
        return {"action": "chat"}
    if "hc-sr04" in last:
        return {"action": "search", "queries": ["HC-SR04"]}
    return {"action": "search", "queries": ["ESP32"]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            if time.monotonic() - START < float(os.environ.get("FAKE_LLAMA_LOAD_SECONDS", "0.5")):
                return self._json(503, {"error": {"message": "Loading model"}})
            return self._json(200, {"status": "ok"})
        if self.path == "/v1/models":
            return self._json(200, {"data": [{"id": ALIAS}]})
        self._json(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body["messages"]
        if not body.get("stream"):
            assert body.get("response_format") == {"type": "json_object"}, "expected json mode"
            content = json.dumps(plan_for(msgs[-1]["content"]))
            return self._json(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})
        text = "Best pick: Electra at 265 EGP [2], Makers is 280 EGP [1]. The 38-pin board [3] is out of stock."
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for i in range(0, len(text), 8):
            chunk = {"choices": [{"delta": {"content": text[i:i + 8]}}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--help" in args:
        print(HELP)
        sys.exit(0)
    cpu = ("--device" in args and args[args.index("--device") + 1] == "none") or (
        "-ngl" in args and args[args.index("-ngl") + 1] == "0")
    if os.environ.get("FAKE_LLAMA_FAIL_GPU") == "1" and not cpu:
        print("ggml_metal_init: error: failed to create device", flush=True)
        sys.exit(1)
    model = args[args.index("-m") + 1]
    assert os.path.exists(model), model
    ALIAS = args[args.index("--alias") + 1] if "--alias" in args else "model"
    START = time.monotonic()
    port = int(args[args.index("--port") + 1])
    print(f"fake llama-server listening on {port} (cpu={cpu})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
