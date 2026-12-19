"""FastAPI server: serves the chat page and streams agent events as NDJSON."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import paths
from .agent import Agent
from .llm import LLM, LLMError
from .runtime import RuntimeManager, human
from .stores import build_stores

VERSION = "1.0.0"


def load_config(path: Optional[Path] = None) -> dict:
    cfg = json.loads(Path(path or os.environ.get("PARTSCOUT_CONFIG") or paths.config_path()).read_text(encoding="utf-8"))
    llm = cfg.setdefault("llm", {})
    for key, env in (("provider", "LLM_PROVIDER"), ("base_url", "LLM_BASE_URL"), ("model", "LLM_MODEL")):
        if os.environ.get(env):
            llm[key] = os.environ[env]
    return cfg


class ChatRequest(BaseModel):
    messages: list
    model: Optional[str] = None


def create_app(cfg: dict, runtime: Optional[RuntimeManager] = None) -> FastAPI:
    llm_cfg = cfg["llm"]
    bundled = llm_cfg.get("provider", "bundled") == "bundled"
    if bundled and runtime is None:
        runtime = RuntimeManager(cfg["bundled"])
    state: dict = {}

    def llm_status() -> tuple[bool, str]:
        if not bundled:
            return True, ""
        if runtime.ready:
            return True, ""
        st = runtime.status
        if st["state"] in ("downloading", "downloading_engine") and st.get("total"):
            pct = st["downloaded"] / st["total"] * 100
            return False, f"The AI model is still downloading ({pct:.0f}%). Showing store results without it for now."
        if st["state"] == "error":
            return False, f"The AI model couldn't start: {st['message']}"
        return False, "The AI model is still getting ready. Showing store results without it for now."

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if bundled:
            llm = LLM("openai", runtime.base_url, model=runtime.alias,
                      temperature=float(llm_cfg.get("temperature", 0.3)),
                      timeout=float(llm_cfg.get("timeout_seconds", 300)), json_format=True)
            runtime.start()
        else:
            llm = LLM(llm_cfg.get("provider", "ollama"), llm_cfg.get("base_url", "http://localhost:11434"),
                      model=llm_cfg.get("model", ""), temperature=float(llm_cfg.get("temperature", 0.3)),
                      timeout=float(llm_cfg.get("timeout_seconds", 180)))
        http = httpx.AsyncClient(follow_redirects=True, timeout=20)
        stores = build_stores(cfg.get("stores", []))
        state.update(llm=llm, http=http, stores=stores,
                     agent=Agent(llm, stores, http, cfg.get("search", {}), llm_status=llm_status))
        try:
            yield
        finally:
            if bundled:
                runtime.stop()
            await http.aclose()
            await llm.aclose()

    app = FastAPI(title="PartScout", version=VERSION, lifespan=lifespan)
    app.state.runtime = runtime
    app.state.partscout = state

    @app.get("/")
    async def index():
        return FileResponse(paths.static_dir() / "index.html")

    @app.get("/api/info")
    async def info():
        return {
            "app": "partscout", "version": VERSION, "mode": "bundled" if bundled else "external",
            "provider": "bundled" if bundled else llm_cfg.get("provider"),
            "stores": [{"name": s.name, "enabled": s.enabled, "type": s.kind} for s in state["stores"]],
        }

    @app.get("/api/setup")
    async def setup():
        if not bundled:
            return {"mode": "external", "state": "ready"}
        st = dict(runtime.status)
        if st["state"] == "ready" and not runtime.ready:
            st = {**st, "state": "error", "message": "The AI engine stopped unexpectedly."}
            runtime.status = st
        if st.get("total"):
            st["total_h"] = human(st["total"])
            st["downloaded_h"] = human(st.get("downloaded") or 0)
            st["speed_h"] = human(st.get("speed") or 0) + "/s"
        return {"mode": "bundled", **st}

    @app.post("/api/setup/retry")
    async def setup_retry():
        if bundled:
            runtime.retry()
        return {"ok": True}

    @app.get("/api/models")
    async def models():
        if bundled:
            ready, why = llm_status()
            return {"ok": ready, "models": [runtime.alias] if ready else [], "default": runtime.alias,
                    "error": why or None}
        llm: LLM = state["llm"]
        try:
            names = await llm.list_models()
            return {"ok": True, "models": names, "default": llm.default_model or (names[0] if names else None)}
        except LLMError as e:
            return JSONResponse({"ok": False, "models": [], "default": None, "error": str(e)})

    @app.get("/api/search")
    async def search(q: str):
        """Search the stores directly, without the model (handy for testing)."""
        out = {}
        async for ev in state["agent"].search([q]):
            if ev["type"] == "results":
                out = ev["groups"][0]
        return out

    @app.post("/api/chat")
    async def chat(req: ChatRequest):
        agent: Agent = state["agent"]
        model = None if bundled else (req.model or None)

        async def gen():
            try:
                async for ev in agent.run(req.messages, model=model):
                    yield json.dumps(ev, ensure_ascii=False) + "\n"
            except Exception as e:  # never leave the page hanging
                yield json.dumps({"type": "error", "text": f"{type(e).__name__}: {e}"}) + "\n"
                yield json.dumps({"type": "done", "history_text": ""}) + "\n"

        return StreamingResponse(gen(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
