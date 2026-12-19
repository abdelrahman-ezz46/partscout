"""Relevance scoring: shop search boxes return loose matches (an ESP32 query also
returns ESP32 cases and displays), so every product is scored against the query
before prices are compared."""

from __future__ import annotations

import re

from .stores import Product

STOPWORDS = {
    "the", "a", "an", "for", "with", "and", "or", "of", "in", "to", "price", "prices",
    "buy", "egypt", "cheap", "cheapest", "best", "original",
}
# Words that usually mean "accessory for the part" rather than the part itself.
ACCESSORY_WORDS = {
    "shield", "case", "cable", "holder", "socket", "adapter", "expansion", "enclosure",
    "cover", "programmer", "charger", "mount", "bracket", "kit", "box", "connector",
}


def _norm(text: str) -> str:
    text = text.lower()
    text = re.sub(r"(?<=[a-z0-9])[-_/.](?=[a-z0-9])", "", text)  # hc-sr04 -> hcsr04
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", text).strip()


def query_tokens(query: str) -> list[str]:
    return [t for t in _norm(query).split() if t not in STOPWORDS]


def _has_digit(tok: str) -> bool:
    return any(c.isdigit() for c in tok)


def _core_number(tok: str) -> str:
    """LM7805 -> 7805, ATmega328P -> 328, NE555P -> 555."""
    m = re.search(r"\d{3,}", tok)
    return m.group(0) if m else ""


def relevance(query: str, title: str) -> float:
    q = query_tokens(query)
    if not q:
        return 0.0
    t_norm = _norm(title)
    t_words = set(t_norm.split())
    t_compact = t_norm.replace(" ", "")

    got = total = 0.0
    for tok in q:
        weight = 2.0 if _has_digit(tok) else 1.0
        total += weight
        if tok in t_words or (len(tok) >= 2 and tok in t_compact):
            got += weight
        elif _has_digit(tok):
            core = _core_number(tok)
            if core and core in t_compact:
                got += weight * 0.75  # same part, different prefix/suffix (LM7805 vs L7805CV)
            else:
                return 0.0  # a part number that isn't in the title: not this part
    score = got / total

    # accessory words the user didn't ask for
    extra = (ACCESSORY_WORDS & t_words) - set(q)
    score -= min(0.3, 0.15 * len(extra))

    # "MP3 Shield for Arduino UNO": the query only appears after "for"
    padded = f" {t_norm} "
    if " for " in padded:
        first_hit = min((padded.find(tok) for tok in q if padded.find(tok) >= 0), default=-1)
        if first_hit > padded.find(" for "):
            score -= 0.3
    return max(0.0, round(score, 3))


def rank_products(query: str, products: list[Product], min_relevance: float, per_store: int) -> list[dict]:
    """Keep close matches, at most `per_store` per shop, cheapest first within
    each relevance tier, out-of-stock items last."""
    scored = []
    for p in products:
        if not p.title or not p.url:
            continue
        s = relevance(query, p.title)
        if s >= min_relevance:
            scored.append((s, p))

    by_store: dict[str, list[tuple[float, Product]]] = {}
    for s, p in scored:
        by_store.setdefault(p.store, []).append((s, p))

    kept: list[tuple[float, Product]] = []
    for items in by_store.values():
        items.sort(key=lambda sp: (-sp[0], sp[1].in_stock is False, sp[1].price is None, sp[1].price or 0))
        kept.extend(items[:per_store])

    def sort_key(sp: tuple[float, Product]):
        s, p = sp
        tier = 0 if s >= 0.9 else 1
        return (p.in_stock is False, tier, p.price is None, p.price or 0)

    kept.sort(key=sort_key)
    seen = set()
    out = []
    for s, p in kept:
        if p.url in seen:
            continue
        seen.add(p.url)
        out.append({**p.to_dict(), "relevance": s})
    return out
