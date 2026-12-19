import pytest

from app.agent import heuristic_plan, parse_plan
from app.llm import ThinkFilter, strip_think
from app.ranking import rank_products, relevance
from app.stores import (
    Product, StoreBlocked, parse_amazon_search, parse_jsonld_itemlist, parse_odoo_shop,
    parse_price, parse_shopify_suggest, parse_woo_store_api,
)
from tests import fixtures as fx


# ---------------------------------------------------------------- parsers

def test_woo_store_api():
    ps = parse_woo_store_api(fx.WOO_STORE_API, "Makers")
    assert len(ps) == 4
    assert ps[0].title.startswith("ELECROW CrowPanel ESP32 4.2\u201d E-paper HMI Display with 400\u00d7300")
    assert ps[0].price == 2950.0 and ps[0].in_stock is True
    assert ps[1].price == 280.0 and ps[1].image is None
    assert ps[2].in_stock is False
    assert ps[3].price == 40.0  # variable product -> min of range


def test_shopify_suggest():
    ps = parse_shopify_suggest(fx.SHOPIFY_SUGGEST, "Future", "https://store.fut-electronics.com")
    assert ps[0].url == "https://store.fut-electronics.com/products/esp32-s3-devkitc-1-copy"
    assert ps[0].price == 490.0 and ps[0].in_stock is True
    assert ps[1].in_stock is False and ps[1].image.endswith("esp32.jpg")


def test_odoo_shop():
    ps = parse_odoo_shop(fx.ODOO_SHOP, "RAM", "https://www.ram-e-shop.com")
    assert len(ps) == 2
    assert ps[0].title == "ESP32 Development Board 30 PIN - CP2102"
    assert ps[0].url == "https://www.ram-e-shop.com/shop/esp32-development-board-30-pin-9001"
    assert ps[0].price == 295.0 and ps[0].in_stock is None
    assert ps[0].image.startswith("https://www.ram-e-shop.com/web/image/")
    assert ps[1].price == 1050.0 and ps[1].in_stock is False


def test_jsonld_itemlist():
    ps = parse_jsonld_itemlist(fx.JSONLD_PAGE, "Electra")
    assert len(ps) == 2
    assert ps[0].price == 380.0 and ps[0].in_stock is False
    assert ps[1].in_stock is True and ps[1].image == "https://electra.store/storage/1/a.jpg"


def test_amazon():
    ps = parse_amazon_search(fx.AMAZON_PAGE, "Amazon.eg", "https://www.amazon.eg")
    assert len(ps) == 1  # sponsored and empty-asin results skipped
    assert ps[0].url == "https://www.amazon.eg/dp/B0TEST0001"
    assert ps[0].price == 449.0  # not the struck-through list price
    with pytest.raises(StoreBlocked):
        parse_amazon_search(fx.AMAZON_CAPTCHA, "Amazon.eg", "https://www.amazon.eg")


@pytest.mark.parametrize("raw,val", [
    ("EGP 1,234.50", 1234.5), ("LE 1,850.00", 1850.0), ("٣٥٠ جنيه", 350.0), ("", None), (None, None), (12, 12.0),
])
def test_parse_price(raw, val):
    assert parse_price(raw) == val


# ---------------------------------------------------------------- ranking

@pytest.mark.parametrize("q,title,ok", [
    ("ESP32", "ESP32 Development Board WIFI and Bluetooth 30-Pin with CP2102", True),
    ("ESP32", "ESP-32S WiFi Module", True),
    ("HC-SR04", "HC-SR04 Ultrasonic Sensor Detector 3.3V-5V", True),
    ("HC-SR04 ultrasonic", "Ultrasonic Sensor HCSR04", True),
    ("LM7805", "L7805CV Voltage Regulator 5V 1.5A", True),
    ("7805", "LM7805 Voltage Regulator TO-220", True),
    ("1N4007", "Diode 1N4007 1A 1000V", True),
    ("1N4007", "Diode 1N4148 Switching", False),
    ("Arduino UNO", "Arduino Uno Rev3", True),
    ("Arduino UNO", "MP3 Shield for Arduino UNO and MEGA", False),
    ("ESP32", "Arduino Nano ATmega328P", False),
    ("NE555", "NE555P Timer IC DIP-8", True),
])
def test_relevance(q, title, ok):
    assert (relevance(q, title) >= 0.6) is ok, relevance(q, title)


def test_rank_products_orders_by_stock_then_price():
    ps = (parse_woo_store_api(fx.WOO_STORE_API, "Makers")
          + parse_jsonld_itemlist(fx.JSONLD_PAGE, "Electra")
          + parse_shopify_suggest(fx.SHOPIFY_SUGGEST, "Future", "https://x"))
    items = rank_products("ESP32", ps, 0.6, per_store=4)
    prices = [(i["store"], i["price"], i["in_stock"]) for i in items]
    assert prices[0] == ("Electra", 265.0, True)
    assert prices[1] == ("Makers", 280.0, True)
    assert all(i["in_stock"] is not False for i in items[:4])
    assert items[-1]["in_stock"] is False
    assert not any("HC-SR04" in i["title"] for i in items)


def test_rank_per_store_cap():
    ps = [Product("S", f"ESP32 board v{i}", 100 + i, f"https://s/{i}", True) for i in range(10)]
    assert len(rank_products("esp32", ps, 0.6, per_store=3)) == 3


# ---------------------------------------------------------------- planning / llm helpers

def test_parse_plan():
    assert parse_plan('{"action":"search","queries":["ESP32","esp32","LM7805"]}', 3) == {
        "action": "search", "queries": ["ESP32", "LM7805"]}
    assert parse_plan('<think>hmm</think> sure: {"action": "chat"}', 3) == {"action": "chat"}
    assert parse_plan('{"action":"search","query":"NE555"}', 3)["queries"] == ["NE555"]
    assert parse_plan("not json", 3) is None
    assert parse_plan('{"action":"search","queries":[]}', 3) is None


def test_heuristic_plan():
    assert heuristic_plan("what is the price of ESP32?") == {"action": "search", "queries": ["ESP32"]}
    assert heuristic_plan("بكام HC-SR04؟")["queries"] == ["HC-SR04"]
    assert heuristic_plan("hello there") == {"action": "chat"}
    assert heuristic_plan("I need IRF540N")["action"] == "search"


def test_think_filter_split_tags():
    f = ThinkFilter()
    chunks = ["Hel", "lo <th", "ink>secret ", "stuff</thi", "nk> world", "!"]
    out = "".join(f.feed(c) for c in chunks) + f.flush()
    assert out == "Hello  world!"
    assert strip_think("<think>x</think>{\"a\":1}") == '{"a":1}'


def test_amazon_bot_page_without_results_is_blocked():
    with pytest.raises(StoreBlocked):
        parse_amazon_search("<html><body><script>challenge()</script></body></html>", "Amazon.eg", "https://www.amazon.eg")
    assert parse_amazon_search('<div class="s-main-slot"></div>', "Amazon.eg", "https://www.amazon.eg") == []


def test_best_item_and_listing():
    from app.agent import best_item, results_as_text
    items = [
        {"id": 1, "store": "A", "title": "ESP32 case", "price": 50.0, "in_stock": True, "relevance": 0.7},
        {"id": 2, "store": "B", "title": "ESP32 board", "price": 280.0, "in_stock": True, "relevance": 1.0},
        {"id": 3, "store": "C", "title": "ESP32 board", "price": 265.0, "in_stock": True, "relevance": 1.0},
        {"id": 4, "store": "D", "title": "ESP32 board", "price": 200.0, "in_stock": False, "relevance": 1.0},
    ]
    assert best_item(items)["id"] == 3  # cheapest close match that's in stock
    text = results_as_text([{"query": "ESP32", "items": items, "stores": []}])
    assert "Cheapest in stock: [3] C, 265.00 EGP" in text
