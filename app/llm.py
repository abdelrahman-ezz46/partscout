"""Client for a local model server.

provider "ollama":  Ollama's own API       (base_url like http://localhost:11434)
provider "openai":  any OpenAI-compatible server: llama.cpp `llama-server`,
                    LM Studio, vLLM, Jan ... (base_url like http://localhost:8080/v1)
"""

from __future__ import annotations

import json
import re
from typing import AsyncIterator

import httpx

THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.S)


def strip_think(text: str) -> str:
    return THINK_RE.sub("", text).strip()


class ThinkFilter:
    """Removes <think>...</think> blocks from a token stream (reasoning models)."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buf = ""
        self.inside = False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = []
        while self.buf:
            if self.inside:
                i = self.buf.find(self.CLOSE)
                if i < 0:
                    self.buf = self.buf[-(len(self.CLOSE) - 1):]
                    break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.inside = False
            else:
                i = self.buf.find(self.OPEN)
                if i >= 0:
                    out.append(self.buf[:i])
                    self.buf = self.buf[i + len(self.OPEN):]
                    self.inside = True
                    continue
                # keep a possible partial "<think" at the end
                keep = 0
                for k in range(len(self.OPEN) - 1, 0, -1):
                    if self.buf.endswith(self.OPEN[:k]):
                        keep = k
                        break
                out.append(self.buf[: len(self.buf) - keep])
                self.buf = self.buf[len(self.buf) - keep:]
                break
        return "".join(out)

    def flush(self) -> str:
        rest = "" if self.inside else self.buf
        self.buf = ""
        return rest


class LLMError(Exception):
    pass


class LLM:
    def __init__(self, provider: str, base_url: str, model: str = "", temperature: float = 0.3,
                 timeout: float = 180, json_format: bool = False):
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.default_model = model
        self.temperature = temperature
        # send response_format={"type":"json_object"} (llama-server supports it; not every server does)
        self.json_format = json_format
        # trust_env=False: never route localhost traffic through a system proxy
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False)
        self._resolved: str | None = None

    async def aclose(self):
        await self.client.aclose()

    async def list_models(self) -> list[str]:
        try:
            if self.provider == "ollama":
                r = await self.client.get(f"{self.base_url}/api/tags")
                r.raise_for_status()
                names = [m["name"] for m in r.json().get("models", [])]
            else:
                r = await self.client.get(f"{self.base_url}/models")
                r.raise_for_status()
                names = [m["id"] for m in r.json().get("data", [])]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise LLMError(f"Can't reach the model server at {self.base_url}: {e}") from e
        return [n for n in names if "embed" not in n.lower()]

    async def resolve_model(self, model: str | None) -> str:
        if model:
            return model
        if self.default_model:
            return self.default_model
        if not self._resolved:
            models = await self.list_models()
            if not models:
                raise LLMError("The model server has no chat models installed.")
            self._resolved = models[0]
        return self._resolved

    async def complete(self, messages: list[dict], model: str | None = None, json_mode: bool = False,
                       temperature: float | None = None) -> str:
        model = await self.resolve_model(model)
        temp = self.temperature if temperature is None else temperature
        try:
            if self.provider == "ollama":
                body = {"model": model, "messages": messages, "stream": False,
                        "options": {"temperature": temp}}
                if json_mode:
                    body["format"] = "json"
                r = await self.client.post(f"{self.base_url}/api/chat", json=body)
                if r.status_code >= 400:
                    raise LLMError(_error_text(r))
                return r.json()["message"]["content"]
            body = {"model": model, "messages": messages, "stream": False, "temperature": temp}
            if json_mode and self.json_format:
                body["response_format"] = {"type": "json_object"}
            r = await self.client.post(f"{self.base_url}/chat/completions", json=body)
            if r.status_code >= 400:
                raise LLMError(_error_text(r))
            return r.json()["choices"][0]["message"].get("content") or ""
        except httpx.HTTPError as e:
            raise LLMError(f"Model server error: {e!r}") from e

    async def stream(self, messages: list[dict], model: str | None = None) -> AsyncIterator[str]:
        model = await self.resolve_model(model)
        think = ThinkFilter()
        try:
            if self.provider == "ollama":
                body = {"model": model, "messages": messages, "stream": True,
                        "options": {"temperature": self.temperature}}
                async with self.client.stream("POST", f"{self.base_url}/api/chat", json=body) as r:
                    if r.status_code >= 400:
                        await r.aread()
                        raise LLMError(_error_text(r))
                    async for line in r.aiter_lines():
                        if not line.strip():
                            continue
                        obj = json.loads(line)
                        if obj.get("error"):
                            raise LLMError(obj["error"])
                        text = think.feed((obj.get("message") or {}).get("content") or "")
                        if text:
                            yield text
                        if obj.get("done"):
                            break
            else:
                body = {"model": model, "messages": messages, "stream": True,
                        "temperature": self.temperature}
                async with self.client.stream("POST", f"{self.base_url}/chat/completions", json=body) as r:
                    if r.status_code >= 400:
                        await r.aread()
                        raise LLMError(_error_text(r))
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        obj = json.loads(data)
                        choices = obj.get("choices") or [{}]
                        text = think.feed((choices[0].get("delta") or {}).get("content") or "")
                        if text:
                            yield text
        except httpx.HTTPError as e:
            raise LLMError(f"Model server error: {e!r}") from e
        rest = think.flush()
        if rest:
            yield rest


def _error_text(r: httpx.Response) -> str:
    try:
        data = r.json()
        msg = data.get("error")
        if isinstance(msg, dict):
            msg = msg.get("message")
        return f"Model server returned {r.status_code}: {msg or r.text[:200]}"
    except ValueError:
        return f"Model server returned {r.status_code}: {r.text[:200]}"
