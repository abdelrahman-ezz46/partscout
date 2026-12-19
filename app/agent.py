"""The agent loop.

1. plan:     the local model reads the chat and decides "search" (with short store
             queries) or "chat".  If the model is down or returns junk, a keyword
             heuristic decides instead.
2. search:   every query goes to every enabled store in parallel.
3. rank:     close matches only, cheapest first (ranking.py).
4. answer:   the model writes a short comparison citing items as [n]; the page
             turns [n] into links. Links and prices always come from the stores,
             never from the model.

Everything is yielded as small dict events that the web page renders live.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator, Callable

import httpx

from .llm import LLM, LLMError, strip_think
from .ranking import rank_products
from .stores import SearchCache, Store, StoreBlocked

PLANNER_PROMPT = """You are the planning step of a shopping agent for electronic components sold in Egypt.
Read the conversation and decide what to do with the user's LAST message.

Reply with ONE JSON object and nothing else.
- The user wants to find, buy, compare or price a part, IC, module, board, sensor or tool:
  {"action": "search", "queries": ["query 1", "query 2"]}
- Anything else (greetings, how a part works, questions about results already shown):
  {"action": "chat"}

Rules for queries:
- English, short, the way you would type it in a shop's search box: a part number or common name.
- One query per different part, at most 3.
- Use the conversation for follow-ups ("and the 38 pin one?" after ESP32 -> "ESP32 38 pin").
- Leave out words like price, cheap, buy, Egypt, سعر, بكام.

Examples:
"how much is an esp32 in egypt?" -> {"action": "search", "queries": ["ESP32"]}
"I need a 7805 regulator and some 1n4007 diodes" -> {"action": "search", "queries": ["7805", "1N4007"]}
"بكام الـ ultrasonic sensor؟" -> {"action": "search", "queries": ["HC-SR04 ultrasonic"]}
"what's the difference between the CH340 and CP2102 versions?" -> {"action": "chat"}
"hi" -> {"action": "chat"}"""

ANSWER_PROMPT = """You are an electronics shopping assistant for Egypt. You just searched local stores for the user.
The products found are listed below as numbered items, with prices in EGP.

Write a short comparison:
- Each search has a line "Cheapest in stock". That item is the cheapest one already worked out for you: recommend it as the best pick, unless its title shows it isn't the part the user asked for. Don't compare prices yourself.
- Cite items like [3].
- Mention differences only when they are written in the titles (variant, chip, pin count, connector). Don't guess anything the titles don't say, such as whether a board is original or a clone.
- Say if something is out of stock, or looks like an accessory instead of the part itself.
- Use only the prices and facts in the list. Never invent prices, stores or links, and don't print URLs: the user sees clickable cards and every [n] becomes a link.
- If nothing matched, say so and suggest other names or part numbers to try.
- Under 120 words. Reply in the language the user wrote in (Arabic or English)."""

CHAT_PROMPT = """You are PartScout, a friendly assistant for electronics hobbyists and engineers in Egypt.
You can search these stores when the user asks about buying or pricing a part: {stores}.
Answer questions about components clearly and briefly. Never make up prices: if the user wants
a price, tell them to ask for it and you will search the stores.
Reply in the language the user wrote in."""

SEARCH_HINT = re.compile(
    r"\b(price|prices|cost|how much|buy|cheap|cheapest|find|available|stock|where can i get|compare)\b"
    r"|سعر|بكام|اشتري|متوفر|عايز|محتاج|ارخص",
    re.I,
)
PART_NUMBER = re.compile(r"\b(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9-]{2,}\b")
FILLER = re.compile(
    r"\b(what|whats|what's|is|the|price|prices|of|how|much|cost|costs|buy|cheap|cheapest|find|me|in|egypt|"
    r"available|for|a|an|i|need|want|where|can|get|please|stock|compare)\b|سعر|بكام|اشتري|متوفر|عايز|محتاج|ارخص|[?؟!.,]",
    re.I,
)


def heuristic_plan(text: str) -> dict:
    """Used when the model is unavailable or its answer isn't valid JSON."""
    if SEARCH_HINT.search(text) or PART_NUMBER.search(text):
        q = re.sub(r"\s+", " ", FILLER.sub(" ", text)).strip()
        if q:
            return {"action": "search", "queries": [q[:60]]}
    return {"action": "chat"}


def parse_plan(raw: str, max_queries: int) -> dict | None:
    raw = strip_think(raw)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    action = str(obj.get("action", "")).lower()
    if action == "search":
        queries = obj.get("queries") or ([obj["query"]] if obj.get("query") else [])
        queries = [str(q).strip() for q in queries if str(q).strip()]
        seen, uniq = set(), []
        for q in queries:
            if q.lower() not in seen:
                seen.add(q.lower())
                uniq.append(q[:80])
        if uniq:
            return {"action": "search", "queries": uniq[:max_queries]}
        return None
    if action == "chat":
        return {"action": "chat"}
    return None


def clean_history(messages: list[dict], limit: int = 8, max_chars: int = 2000) -> list[dict]:
    """Keep the conversation small enough for a local model's context window."""
    out = []
    for m in messages[-limit:]:
        role = m.get("role")
        content = str(m.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            out.append({"role": role, "content": content[:max_chars]})
    return out


def fmt_price(p: float | None) -> str:
    return "price not shown" if p is None else f"{p:,.2f} EGP"


def fmt_stock(s: bool | None) -> str:
    return {True: "in stock", False: "out of stock"}.get(s, "stock not shown")


def best_item(items: list[dict]) -> dict | None:
    """Cheapest close match that isn't marked out of stock (items come ranked)."""
    good = [i for i in items if i["in_stock"] is not False and i["price"] is not None]
    if not good:
        return None
    top = [i for i in good if i.get("relevance", 1) >= 0.9] or good
    return min(top, key=lambda i: i["price"])


def results_as_text(groups: list[dict]) -> str:
    lines = []
    for g in groups:
        lines.append(f'Search: "{g["query"]}"')
        best = best_item(g["items"])
        if best:
            lines.append(f'  Cheapest in stock: [{best["id"]}] {best["store"]}, {fmt_price(best["price"])}')
        if not g["items"]:
            lines.append("  (no matching products)")
        for it in g["items"]:
            lines.append(f'  [{it["id"]}] {it["store"]} | {it["title"]} | {fmt_price(it["price"])} | {fmt_stock(it["in_stock"])}')
        failed = [s["store"] for s in g["stores"] if s["status"] != "ok"]
        if failed:
            lines.append(f"  (could not search: {', '.join(failed)})")
    return "\n".join(lines)


def fallback_summary(groups: list[dict]) -> str:
    """Plain summary when the model can't be reached."""
    parts = []
    for g in groups:
        items = g["items"]
        if not items:
            parts.append(f'No close match for **{g["query"]}** in the stores that answered.')
            continue
        best = best_item(items) or items[0]
        parts.append(
            f'Cheapest match for **{g["query"]}**: {best["store"]}, {fmt_price(best["price"])} [{best["id"]}]'
            + ("" if best["in_stock"] is not False else " (out of stock)")
            + f". {len(items)} options compared below."
        )
    parts.append("_(Made without the AI model, which isn't available right now.)_")
    return "\n\n".join(parts)


def _always_ready() -> tuple[bool, str]:
    return True, ""


class Agent:
    def __init__(self, llm: LLM, stores: list[Store], http: httpx.AsyncClient, settings: dict[str, Any],
                 llm_status: Callable[[], tuple[bool, str]] = _always_ready):
        self.llm = llm
        self.llm_status = llm_status  # (ready, why-not) - e.g. model still downloading
        self.stores = stores
        self.http = http
        self.timeout = float(settings.get("timeout_seconds", 15))
        self.max_queries = int(settings.get("max_queries", 3))
        self.per_store = int(settings.get("max_results_per_store", 4))
        self.min_relevance = float(settings.get("min_relevance", 0.6))
        self.cache = SearchCache(float(settings.get("cache_minutes", 10)) * 60)
        self.chat_prompt = CHAT_PROMPT.replace(
            "{stores}", ", ".join(s.name for s in stores if s.enabled) or "none configured"
        )

    # ---------------------------------------------------------------- search

    async def _search_one(self, store: Store, q: str) -> dict:
        base = {"store": store.name, "query": q, "search_url": store.search_page(q)}
        cached = self.cache.get(store.name, q)
        if cached is not None:
            return {**base, "status": "ok", "products": cached, "cached": True}
        try:
            products = await asyncio.wait_for(store.search(self.http, q), self.timeout)
            self.cache.put(store.name, q, products)
            return {**base, "status": "ok", "products": products}
        except StoreBlocked as e:
            return {**base, "status": "blocked", "products": [], "error": str(e)}
        except asyncio.TimeoutError:
            return {**base, "status": "error", "products": [], "error": f"timed out after {self.timeout:.0f}s"}
        except Exception as e:  # network errors, layout changes...
            return {**base, "status": "error", "products": [], "error": f"{type(e).__name__}: {e}"[:200]}

    async def search(self, queries: list[str]) -> AsyncIterator[dict]:
        """Yields one 'store' event per finished (store, query), then 'results'."""
        active = [s for s in self.stores if s.enabled]
        tasks = [asyncio.create_task(self._search_one(s, q)) for q in queries for s in active]
        done: list[dict] = []
        for fut in asyncio.as_completed(tasks):
            r = await fut
            done.append(r)
            yield {
                "type": "store", "store": r["store"], "query": r["query"], "status": r["status"],
                "count": len(r["products"]), "error": r.get("error"), "search_url": r["search_url"],
            }

        groups, next_id = [], 1
        for q in queries:
            rs = [r for r in done if r["query"] == q]
            products = [p for r in rs for p in r["products"]]
            items = rank_products(q, products, self.min_relevance, self.per_store)
            for it in items:
                it["id"] = next_id
                next_id += 1
            matched = {it["store"] for it in items}
            stores = [
                {
                    "store": r["store"], "status": r["status"], "error": r.get("error"),
                    "found": len(r["products"]),
                    "matched": sum(1 for it in items if it["store"] == r["store"]),
                    "search_url": r["search_url"],
                }
                for r in sorted(rs, key=lambda r: (r["store"] not in matched, r["store"]))
            ]
            groups.append({"query": q, "items": items, "stores": stores})
        yield {"type": "results", "groups": groups}

    # ---------------------------------------------------------------- loop

    async def plan(self, history: list[dict], model: str | None) -> tuple[dict, str | None]:
        last = history[-1]["content"]
        forced = re.match(r"^\s*/(?:search|s)\s+(.+)", last, re.I | re.S)
        if forced:
            qs = [q.strip() for q in re.split(r"[,;\n]", forced.group(1)) if q.strip()]
            return {"action": "search", "queries": qs[: self.max_queries]}, None
        ready, why = self.llm_status()
        if not ready:
            return heuristic_plan(last), why
        convo = "\n".join(f'{m["role"].upper()}: {m["content"][:600]}' for m in history[-6:])
        msgs = [
            {"role": "system", "content": PLANNER_PROMPT},
            {"role": "user", "content": f"Conversation:\n{convo}\n\nJSON for the LAST user message:"},
        ]
        try:
            raw = await self.llm.complete(msgs, model=model, json_mode=True, temperature=0)
        except LLMError as e:
            return heuristic_plan(last), str(e)
        plan = parse_plan(raw, self.max_queries)
        return (plan or heuristic_plan(last)), None

    async def run(self, messages: list[dict], model: str | None = None) -> AsyncIterator[dict]:
        history = clean_history(messages)
        if not history or history[-1]["role"] != "user":
            yield {"type": "error", "text": "No user message."}
            return

        yield {"type": "status", "text": "Reading your message…"}
        plan, llm_error = await self.plan(history, model)
        if llm_error:
            yield {"type": "warning", "text": llm_error}

        if plan["action"] == "chat":
            if llm_error:
                text = ("The AI model isn't available right now, so I can only search stores. "
                        "Ask for a part, e.g. “price of ESP32”, or type /search followed by a part name.")
                yield {"type": "token", "text": text}
                yield {"type": "done", "history_text": text}
                return
            answer = ""
            msgs = [{"role": "system", "content": self.chat_prompt}, *history]
            try:
                async for tok in self.llm.stream(msgs, model=model):
                    answer += tok
                    yield {"type": "token", "text": tok}
            except LLMError as e:
                yield {"type": "error", "text": str(e)}
            yield {"type": "done", "history_text": answer}
            return

        queries = plan["queries"]
        yield {"type": "plan", "queries": queries, "stores": [s.name for s in self.stores if s.enabled]}
        groups: list[dict] = []
        async for ev in self.search(queries):
            if ev["type"] == "results":
                groups = ev["groups"]
            yield ev

        listing = results_as_text(groups)
        answer = ""
        if not llm_error:
            ready, why = self.llm_status()
            if not ready:
                llm_error = why
        if llm_error:
            answer = fallback_summary(groups)
            yield {"type": "token", "text": answer}
        else:
            yield {"type": "status", "text": "Comparing prices…"}
            msgs = [
                {"role": "system", "content": ANSWER_PROMPT},
                *history[:-1],
                {"role": "user", "content": f"{history[-1]['content']}\n\n--- Store results ---\n{listing}"},
            ]
            try:
                async for tok in self.llm.stream(msgs, model=model):
                    answer += tok
                    yield {"type": "token", "text": tok}
            except LLMError as e:
                yield {"type": "warning", "text": str(e)}
                answer = fallback_summary(groups)
                yield {"type": "token", "text": answer}

        yield {"type": "done", "history_text": f"{answer.strip()}\n\n[Results I showed]\n{listing}"}
