"""Fake Ollama + fake store endpoints for an offline end-to-end run.

    python -m uvicorn tests.fake_services:app --port 9001
"""

import asyncio
import json

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from tests import fixtures as fx

app = FastAPI()


@app.get("/api/tags")
async def tags():
    return {"models": [{"name": "qwen2.5:7b"}, {"name": "llama3.2:3b"}, {"name": "nomic-embed-text"}]}


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    msgs = body["messages"]
    if not body.get("stream"):
        convo = msgs[-1]["content"].lower()
        last = convo.rsplit("user:", 1)[-1]
        if "hello" in last or "difference" in last:
            plan = {"action": "chat"}
        else:
            plan = {"action": "search", "queries": ["ESP32"]}
        return {"message": {"role": "assistant", "content": "<think>planning</think>" + json.dumps(plan)}, "done": True}

    is_answer = "Store results" in msgs[-1]["content"]
    text = (
        "<think>let me compare</think>The best pick is the **ESP32 30-pin board** from Electra at 265 EGP [1], "
        "just under Makers' CP2102 version at 280 EGP [2].\n\n"
        "- The S3 board at Future [4] is newer and faster but costs more.\n"
        "- Makers' 38-pin CH340 board [6] is out of stock."
        if is_answer else
        "Hi! Ask me for any part, like *ESP32* or `LM7805`, and I'll compare prices across the stores."
    )

    async def gen():
        for i in range(0, len(text), 6):
            yield json.dumps({"message": {"content": text[i:i + 6]}, "done": False}) + "\n"
            await asyncio.sleep(0.01)
        yield json.dumps({"message": {"content": ""}, "done": True}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/makers/wp-json/wc/store/v1/products")
async def makers():
    await asyncio.sleep(0.3)
    return fx.WOO_STORE_API


@app.get("/spark/wp-json/wc/store/v1/products")
async def spark():
    await asyncio.sleep(0.5)
    return fx.SPARK_STORE_API


@app.get("/future/search/suggest.json")
async def future():
    await asyncio.sleep(0.2)
    return fx.SHOPIFY_SUGGEST


@app.get("/ram/shop")
async def ram():
    await asyncio.sleep(0.6)
    return HTMLResponse(fx.ODOO_SHOP)


@app.get("/electra/products")
async def electra():
    await asyncio.sleep(0.4)
    return HTMLResponse(fx.JSONLD_PAGE)


@app.get("/amazon/s")
async def amazon():
    await asyncio.sleep(0.2)
    return HTMLResponse(fx.AMAZON_CAPTCHA, status_code=503)
