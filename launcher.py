"""PartScout launcher: the entry point of PartScout.exe (and of start.bat / start.sh).

    PartScout.exe                 start everything and open the browser
    PartScout.exe --selftest      download/check the model, start it, run one real
                                  agent round trip and exit (used by the release build)
    PartScout.exe --port 9000     use another web port
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to cp1252
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import httpx
import uvicorn

from app import paths
from app.agent import ANSWER_PROMPT, Agent, results_as_text
from app.main import VERSION, create_app, load_config
from app.runtime import RuntimeManager, free_port

BANNER = r"""
  ___          _   ___                _
 | _ \__ _ _ _| |_/ __| __ ___ _  _| |_
 |  _/ _` | '_|  _\__ \/ _/ _ \ || |  _|
 |_| \__,_|_|  \__|___/\__\___/\_,_|\__|   v{v}
 Electronic part prices across Egyptian stores
"""


def already_running(port: int) -> bool:
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/info", timeout=1.5, trust_env=False)
        return r.status_code == 200 and r.json().get("app") == "partscout"
    except Exception:
        return False


def open_browser_when_up(url: str) -> None:
    def wait_and_open():
        for _ in range(120):
            try:
                if httpx.get(url + "/api/info", timeout=1, trust_env=False).status_code == 200:
                    webbrowser.open(url)
                    return
            except Exception:
                time.sleep(0.5)
    threading.Thread(target=wait_and_open, daemon=True).start()


async def selftest(cfg: dict, models_dir: Path | None) -> int:
    """Real end-to-end check with the real model. Exit code 0 = everything works."""
    t0 = time.monotonic()
    rt = RuntimeManager(cfg["bundled"], models_dir=models_dir)
    print(f"[selftest] model: {rt.model_path}")
    if not await rt.wait_ready(timeout=3600):
        print(f"[selftest] FAIL: runtime not ready: {rt.status}")
        rt.stop()
        return 1
    print(f"[selftest] engine ready on port {rt.port} after {time.monotonic() - t0:.0f}s")

    from app.llm import LLM
    llm = LLM("openai", rt.base_url, model=rt.alias, temperature=0.2, timeout=600, json_format=True)
    http = httpx.AsyncClient()
    try:
        agent = Agent(llm, [], http, cfg.get("search", {}))
        for q, expect in (("how much is an ESP32 in Egypt?", "search"),
                          ("بكام الـ HC-SR04؟", "search"),
                          ("hi, what can you do?", "chat")):
            t = time.monotonic()
            plan, err = await agent.plan([{"role": "user", "content": q}], None)
            print(f"[selftest] plan {q!r} -> {plan} ({time.monotonic() - t:.1f}s)")
            if err or plan["action"] != expect:
                print(f"[selftest] FAIL: unexpected plan (error={err})")
                return 1

        items = [
            {"id": 1, "store": "Electra Store", "title": "ESP32 Development Board 30 Pin Micro USB",
             "price": 265.0, "in_stock": True, "relevance": 1.0},
            {"id": 2, "store": "Makers Electronics", "title": "ESP32 Development Board 30-Pin CP2102",
             "price": 280.0, "in_stock": True, "relevance": 1.0},
            {"id": 3, "store": "Future Electronics", "title": "ESP32 Development Board 38 Pins",
             "price": 450.0, "in_stock": False, "relevance": 1.0},
        ]
        listing = results_as_text([{"query": "ESP32", "items": items, "stores": []}])
        msgs = [{"role": "system", "content": ANSWER_PROMPT},
                {"role": "user", "content": f"how much is an ESP32?\n\n--- Store results ---\n{listing}"}]
        t, text = time.monotonic(), ""
        async for tok in llm.stream(msgs):
            text += tok
        print(f"[selftest] answer ({time.monotonic() - t:.1f}s): {text.strip()[:400]}")
        if len(text.strip()) < 20:
            print("[selftest] FAIL: answer too short")
            return 1
        if "[1]" in text:
            print("[selftest] answer cites the cheapest in-stock item [1]")
        else:
            print("[selftest] note: the answer doesn't cite the cheapest item [1] this time")

        # the web app itself, with the already running engine
        port = free_port(8765)
        app = create_app(cfg, runtime=rt)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                               loop="asyncio", http="h11", ws="none", lifespan="on"))
        task = asyncio.create_task(server.serve())
        async with httpx.AsyncClient(trust_env=False, timeout=30) as c:
            for _ in range(60):
                try:
                    if (await c.get(f"http://127.0.0.1:{port}/api/info")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.5)
            page = await c.get(f"http://127.0.0.1:{port}/")
            setup = (await c.get(f"http://127.0.0.1:{port}/api/setup")).json()
            print(f"[selftest] web page {page.status_code}, {len(page.text)} bytes; setup state {setup['state']}")
            ok = page.status_code == 200 and "PartScout" in page.text and setup["state"] == "ready"
            # one live store search, informative only (shops may block CI machines)
            try:
                r = await c.get(f"http://127.0.0.1:{port}/api/search", params={"q": "ESP32"}, timeout=60)
                g = r.json()
                for s in g.get("stores", []):
                    err = f" ({s['error']})" if s.get("error") else ""
                    print(f"[selftest] live store check: {s['store']}: {s['status']}, "
                          f"{s['found']} found, {s['matched']} matched{err}")
            except Exception as e:
                print(f"[selftest] live store check skipped: {e}")
        server.should_exit = True
        await task
        if not ok:
            print("[selftest] FAIL: web app check")
            return 1
        print(f"[selftest] PASS in {time.monotonic() - t0:.0f}s")
        return 0
    finally:
        await llm.aclose()
        await http.aclose()
        rt.stop()


def main() -> int:
    ap = argparse.ArgumentParser(description="PartScout")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--models-dir", type=Path, default=None, help="where to keep the model file")
    args = ap.parse_args()

    print(BANNER.format(v=VERSION))
    cfg = load_config()

    if args.selftest:
        return asyncio.run(selftest(cfg, args.models_dir))

    if already_running(args.port):
        print(f"PartScout is already running: http://127.0.0.1:{args.port}")
        webbrowser.open(f"http://127.0.0.1:{args.port}")
        return 0

    port = free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    runtime = None
    if cfg["llm"].get("provider", "bundled") == "bundled":
        runtime = RuntimeManager(cfg["bundled"], models_dir=args.models_dir)
    app = create_app(cfg, runtime=runtime)

    print(f"Open {url} in your browser (it should open by itself).")
    print("Keep this window open while you use PartScout. Close it to quit.\n")
    if not args.no_browser:
        open_browser_when_up(url)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                           loop="asyncio", http="h11", ws="none", lifespan="on"))
    server.run()
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except KeyboardInterrupt:
        code = 0
    except Exception:
        traceback.print_exc()
        print("\nPartScout hit an error (details above). Logs are in:", paths.LOG_DIR)
        if getattr(sys, "frozen", False):
            input("Press Enter to close…")
        code = 1
    sys.exit(code)
