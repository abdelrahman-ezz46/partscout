"""Store adapters.

Each adapter knows how to search one kind of shop platform and returns a list of
Product objects. Parsing is split into pure functions (parse_*) so it can be
tested without the network.

Platforms (checked against the live sites in Dec 2026):
  woocommerce  Makers Electronics, Spark  -> /wp-json/wc/store/v1/products?search=
  shopify      Future Electronics         -> /search/suggest.json
  odoo         RAM Electronics            -> /shop?search=  (HTML cards)
  jsonld       Electra Store              -> search page with a schema.org ItemList
  amazon       Amazon.eg                  -> /s?k=  (HTML, often blocks bots)

To add a shop that runs on one of these platforms, add an entry to config.json.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}
HTML_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
JSON_ACCEPT = "application/json, text/plain, */*"


@dataclass
class Product:
    store: str
    title: str
    price: float | None
    url: str
    in_stock: bool | None = None  # None = the store page doesn't say
    image: str | None = None
    currency: str = "EGP"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class StoreBlocked(Exception):
    """The store answered with a captcha / bot wall instead of results."""


# ---------------------------------------------------------------- helpers

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def parse_price(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).translate(_DIGITS)
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def clean_text(value: Any) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", text).strip()


def strip_query(url: str) -> str:
    return url.split("?", 1)[0] if url else url


# ---------------------------------------------------------------- parsers


def parse_woo_store_api(data: Any, store: str) -> list[Product]:
    """WooCommerce Store API: prices are integers in minor units (piastres)."""
    out: list[Product] = []
    if not isinstance(data, list):
        return out
    for p in data:
        prices = p.get("prices") or {}
        minor = int(prices.get("currency_minor_unit") or 0)
        raw = prices.get("price")
        rng = prices.get("price_range") or {}
        if rng.get("min_amount"):
            raw = rng["min_amount"]
        price = None
        if raw not in (None, ""):
            try:
                price = int(raw) / (10**minor)
            except (TypeError, ValueError):
                price = parse_price(raw)
        images = p.get("images") or []
        image = (images[0].get("thumbnail") or images[0].get("src")) if images else None
        out.append(
            Product(
                store=store,
                title=clean_text(p.get("name")),
                price=price,
                url=p.get("permalink") or "",
                in_stock=p.get("is_in_stock"),
                image=image,
                currency=prices.get("currency_code") or "EGP",
            )
        )
    return out


def parse_woo_html(page: str, store: str, base_url: str) -> list[Product]:
    """Fallback for WooCommerce shops whose Store API is closed."""
    soup = BeautifulSoup(page, "html.parser")
    out: list[Product] = []
    for li in soup.select("li.product, div.product.type-product"):
        a = li.select_one("a.woocommerce-LoopProduct-link, a[href*='/product/']")
        title_el = li.select_one(
            ".woocommerce-loop-product__title, .product-title, .product-name, h2, h3"
        )
        if not a or not title_el:
            continue
        price_el = li.select_one(".price ins .amount, .price .amount")
        classes = li.get("class") or []
        stock = False if "outofstock" in classes else True if "instock" in classes else None
        img = li.select_one("img")
        out.append(
            Product(
                store=store,
                title=clean_text(title_el.get_text(" ")),
                price=parse_price(price_el.get_text() if price_el else None),
                url=urljoin(base_url, a.get("href", "")),
                in_stock=stock,
                image=(img.get("data-src") or img.get("src")) if img else None,
            )
        )
    return out


def parse_shopify_suggest(data: Any, store: str, base_url: str) -> list[Product]:
    products = (((data or {}).get("resources") or {}).get("results") or {}).get("products") or []
    out: list[Product] = []
    for p in products:
        image = p.get("image")
        if not image and isinstance(p.get("featured_image"), dict):
            image = p["featured_image"].get("url")
        out.append(
            Product(
                store=store,
                title=clean_text(p.get("title")),
                price=parse_price(p.get("price") or p.get("price_min")),
                url=urljoin(base_url, strip_query(p.get("url") or "")),
                in_stock=p.get("available"),
                image=image,
            )
        )
    return out


_OUT_OF_STOCK = re.compile(r"out of stock|sold out|غير متوفر|نفذ", re.I)


def parse_odoo_shop(page: str, store: str, base_url: str) -> list[Product]:
    soup = BeautifulSoup(page, "html.parser")
    out: list[Product] = []
    for card in soup.select(".oe_product_cart"):
        name = card.select_one("[itemprop=name], .o_wsale_products_item_title a")
        link = card.select_one(".o_wsale_products_item_title a, a.oe_product_image_link")
        if not name or not link:
            continue
        price_el = card.select_one(".product_price .oe_currency_value, [itemprop=price]")
        img = card.select_one("img[itemprop=image], img")
        text = card.get_text(" ")
        out.append(
            Product(
                store=store,
                title=clean_text(name.get_text(" ")),
                price=parse_price(price_el.get("content") or price_el.get_text() if price_el else None),
                url=urljoin(base_url, strip_query(link.get("href", ""))),
                in_stock=False if _OUT_OF_STOCK.search(text) else None,
                image=urljoin(base_url, img.get("src")) if img and img.get("src") else None,
            )
        )
    return out


_LD_RE = re.compile(
    r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I
)


def _first_image(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl")
    return value if isinstance(value, str) else None


def parse_jsonld_itemlist(page: str, store: str) -> list[Product]:
    out: list[Product] = []
    for block in _LD_RE.findall(page):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes if isinstance(nodes, list) else []:
            if not isinstance(node, dict) or node.get("@type") != "ItemList":
                continue
            for el in node.get("itemListElement") or []:
                item = el.get("item", el) if isinstance(el, dict) else None
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                offers = item.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                avail = str(offers.get("availability") or "")
                stock = None
                if avail:
                    stock = any(k in avail for k in ("InStock", "LimitedAvailability", "OnlineOnly"))
                out.append(
                    Product(
                        store=store,
                        title=clean_text(item.get("name")),
                        price=parse_price(offers.get("price") or offers.get("lowPrice")),
                        url=item.get("url") or offers.get("url") or "",
                        in_stock=stock,
                        image=_first_image(item.get("image")),
                        currency=offers.get("priceCurrency") or "EGP",
                    )
                )
    return out


_AMAZON_BLOCK = re.compile(
    r"captcha|Type the characters you see|api-services-support@amazon\.com|To discuss automated access",
    re.I,
)


def parse_amazon_search(page: str, store: str, base_url: str) -> list[Product]:
    if "s-search-result" not in page and "s-main-slot" not in page:
        # a captcha, a JavaScript bot check or an error page instead of results
        why = "a captcha page" if _AMAZON_BLOCK.search(page[:20000]) else "a page without search results"
        raise StoreBlocked(f"Amazon answered with {why} (bot check)")
    soup = BeautifulSoup(page, "html.parser")
    out: list[Product] = []
    for div in soup.select('div[data-component-type="s-search-result"]'):
        asin = (div.get("data-asin") or "").strip()
        if not asin:
            continue
        if div.select_one(".puis-sponsored-label-text, .s-sponsored-label-text"):
            continue
        h2 = div.select_one("h2")
        if not h2:
            continue
        title = h2.get("aria-label") or h2.get_text(" ")
        price_el = div.select_one("span.a-price:not(.a-text-price) span.a-offscreen")
        img = div.select_one("img.s-image")
        out.append(
            Product(
                store=store,
                title=clean_text(title),
                price=parse_price(price_el.get_text() if price_el else None),
                url=f"{base_url.rstrip('/')}/dp/{asin}",
                in_stock=None,
                image=img.get("src") if img else None,
            )
        )
    return out


# ---------------------------------------------------------------- adapters


class Store:
    kind = "base"

    def __init__(self, cfg: dict[str, Any]):
        self.name: str = cfg["name"]
        self.base_url: str = cfg.get("base_url", "").rstrip("/")
        self.enabled: bool = cfg.get("enabled", True)
        self.cfg = cfg

    def search_page(self, q: str) -> str:
        """Link a human can open to see the store's own results."""
        raise NotImplementedError

    async def search(self, client: httpx.AsyncClient, q: str) -> list[Product]:
        raise NotImplementedError

    async def _get(self, client: httpx.AsyncClient, url: str, accept: str) -> httpx.Response:
        r = await client.get(url, headers={**BROWSER_HEADERS, "Accept": accept})
        if r.status_code == 429:  # rate limited: wait a moment and try once more
            await asyncio.sleep(min(float(r.headers.get("Retry-After", "2") or 2), 5))
            r = await client.get(url, headers={**BROWSER_HEADERS, "Accept": accept})
        if r.status_code in (403, 429, 503):
            raise StoreBlocked(f"HTTP {r.status_code}")
        r.raise_for_status()
        return r


class WooCommerceStore(Store):
    kind = "woocommerce"

    def search_page(self, q: str) -> str:
        return f"{self.base_url}/?s={quote_plus(q)}&post_type=product"

    async def search(self, client, q):
        api = f"{self.base_url}/wp-json/wc/store/v1/products?search={quote_plus(q)}&per_page=30"
        try:
            r = await self._get(client, api, JSON_ACCEPT)
            return parse_woo_store_api(r.json(), self.name)
        except (httpx.HTTPStatusError, ValueError, StoreBlocked):
            # Store API closed: fall back to the normal search page
            r = await self._get(client, self.search_page(q), HTML_ACCEPT)
            return parse_woo_html(r.text, self.name, self.base_url)


class ShopifyStore(Store):
    kind = "shopify"

    def search_page(self, q: str) -> str:
        return f"{self.base_url}/search?q={quote_plus(q)}&type=product"

    async def search(self, client, q):
        url = (
            f"{self.base_url}/search/suggest.json?q={quote_plus(q)}"
            "&resources[type]=product&resources[limit]=10"
        )
        r = await self._get(client, url, JSON_ACCEPT)
        return parse_shopify_suggest(r.json(), self.name, self.base_url)


class OdooStore(Store):
    kind = "odoo"

    def search_page(self, q: str) -> str:
        return f"{self.base_url}/shop?search={quote_plus(q)}"

    async def search(self, client, q):
        r = await self._get(client, self.search_page(q), HTML_ACCEPT)
        return parse_odoo_shop(r.text, self.name, self.base_url)


class JsonLdStore(Store):
    kind = "jsonld"

    def search_page(self, q: str) -> str:
        return self.cfg["search_url"].replace("{q}", quote_plus(q))

    async def search(self, client, q):
        r = await self._get(client, self.search_page(q), HTML_ACCEPT)
        return parse_jsonld_itemlist(r.text, self.name)


class AmazonStore(Store):
    kind = "amazon"

    def search_page(self, q: str) -> str:
        return f"{self.base_url}/s?k={quote_plus(q)}&language=en_AE"

    async def search(self, client, q):
        r = await client.get(
            self.search_page(q),
            headers={**BROWSER_HEADERS, "Accept": HTML_ACCEPT},
        )
        if r.status_code in (503, 403, 429):
            raise StoreBlocked(f"Amazon refused the request (HTTP {r.status_code})")
        r.raise_for_status()
        return parse_amazon_search(r.text, self.name, self.base_url)


STORE_TYPES = {
    cls.kind: cls for cls in (WooCommerceStore, ShopifyStore, OdooStore, JsonLdStore, AmazonStore)
}


def build_stores(configs: list[dict[str, Any]]) -> list[Store]:
    stores = []
    for cfg in configs:
        cls = STORE_TYPES.get(cfg.get("type", ""))
        if cls is None:
            raise ValueError(f"Unknown store type {cfg.get('type')!r} for {cfg.get('name')!r}")
        stores.append(cls(cfg))
    return stores


class SearchCache:
    """Small in-memory cache so repeat questions don't hit the shops again."""

    def __init__(self, ttl_seconds: float):
        self.ttl = ttl_seconds
        self._data: dict[tuple[str, str], tuple[float, list[Product]]] = {}

    def get(self, store: str, q: str) -> list[Product] | None:
        hit = self._data.get((store, q.lower()))
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        return None

    def put(self, store: str, q: str, products: list[Product]) -> None:
        self._data[(store, q.lower())] = (time.time(), products)
