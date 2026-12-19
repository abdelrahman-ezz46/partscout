"""Sample store responses, shaped like the live ones checked in Dec 2026."""

import json

WOO_STORE_API = [
    {
        "id": 1, "name": "ELECROW CrowPanel ESP32 4.2&#8221; E-paper HMI Display with 400&#215;300 Resolution",
        "permalink": "https://makerselectronics.com/product/elecrow-crowpanel-esp32-4-2-e-paper/",
        "prices": {"price": "295000", "regular_price": "295000", "currency_code": "EGP",
                   "currency_minor_unit": 2, "price_range": None},
        "is_in_stock": True,
        "images": [{"thumbnail": "https://makerselectronics.com/wp-content/uploads/epaper-300x300.jpg"}],
    },
    {
        "id": 2, "name": "ESP32 Development Board WIFI and Bluetooth 30-Pin with CP2102",
        "permalink": "https://makerselectronics.com/product/esp32-development-board-wifi-and-bluetooth-30-pin-with-cp2102/",
        "prices": {"price": "28000", "currency_code": "EGP", "currency_minor_unit": 2, "price_range": None},
        "is_in_stock": True, "images": [],
    },
    {
        "id": 3, "name": "ESP32 Development Board (WIFI and Bluetooth) 38-Pin with Ch340",
        "permalink": "https://makerselectronics.com/product/esp32-development-board-wifi-and-bluetooth-38-pin-with-ch340/",
        "prices": {"price": "40000", "currency_code": "EGP", "currency_minor_unit": 2,
                   "price_range": None},
        "is_in_stock": False, "images": [],
    },
    {
        "id": 4, "name": "HC-SR04 Ultrasonic Sensor Detector 3.3V-5V",
        "permalink": "https://makerselectronics.com/product/hc-sr04/",
        "prices": {"price": "4000", "currency_code": "EGP", "currency_minor_unit": 2,
                   "price_range": {"min_amount": "4000", "max_amount": "6000"}},
        "is_in_stock": True, "images": [],
    },
]

SPARK_STORE_API = [
    {
        "id": 10, "name": "MP3 Shield for Arduino UNO and MEGA",
        "permalink": "https://spark-e-shop.com/product/mp3-shield-for-arduino-uno-and-mega/",
        "prices": {"price": "38500", "currency_code": "EGP", "currency_minor_unit": 2, "price_range": None},
        "is_in_stock": True, "images": [],
    },
    {
        "id": 11, "name": "ESP32 ESP-WROOM-32 Development Board Type-C",
        "permalink": "https://spark-e-shop.com/product/esp32-wroom-32-type-c/",
        "prices": {"price": "31000", "currency_code": "EGP", "currency_minor_unit": 2, "price_range": None},
        "is_in_stock": True, "images": [],
    },
]

SHOPIFY_SUGGEST = {
    "resources": {"results": {"products": [
        {"title": "ESP32-S3-1N16R8", "url": "/products/esp32-s3-devkitc-1-copy?_pos=1&_psq=esp32&_ss=e",
         "price": "490.00", "available": True,
         "image": "https://cdn.shopify.com/s/files/1/0672/9409/files/esp32s3.jpg"},
        {"title": "ESP32 Development Board 38 Pins", "url": "/products/esp32-38?_pos=2",
         "price": "450.00", "available": False, "image": None,
         "featured_image": {"url": "https://cdn.shopify.com/s/files/esp32.jpg"}},
    ]}}
}

ODOO_SHOP = """
<html><body><div class="o_wsale_products_grid_table_wrapper">
<div class="o_wsale_product_grid_wrapper position-relative h-100 o_wsale_product_grid_wrapper_1_1">
<form action="/shop/cart/update" method="post" class="oe_product_cart h-100 d-flex" itemscope itemtype="http://schema.org/Product">
  <input type="hidden" name="csrf_token" value="x"/>
  <div class="oe_product_image position-relative h-100 flex-grow-0">
    <a class="oe_product_image_link d-block h-100 position-relative" itemprop="url" href="/shop/esp32-development-board-30-pin-9001?search=esp32">
      <span class="oe_product_image_img_wrapper d-flex h-100 justify-content-center">
        <img class="img img-fluid h-100 w-100" itemprop="image" src="/web/image/product.template/9001/image_512/ESP32"/>
      </span>
      <span class="o_ribbon o_not_editable"></span>
    </a>
  </div>
  <div class="o_wsale_product_information position-relative d-flex flex-column">
    <div class="o_wsale_product_information_text flex-grow-1">
      <h6 class="o_wsale_products_item_title mb-2">
        <a class="text-primary text-decoration-none" itemprop="name" href="/shop/esp32-development-board-30-pin-9001?search=esp32">ESP32 Development Board 30 PIN - CP2102</a>
      </h6>
    </div>
    <div class="o_wsale_product_sub d-flex justify-content-between align-items-end">
      <div class="product_price" itemprop="offers" itemscope itemtype="http://schema.org/Offer">
        <span class="h6 mb-0"><span class="oe_currency_value">295.00</span> EGP</span>
      </div>
    </div>
  </div>
</form></div>
<div class="o_wsale_product_grid_wrapper">
<form class="oe_product_cart h-100 d-flex" itemscope itemtype="http://schema.org/Product">
  <div class="oe_product_image"><a class="oe_product_image_link" href="/shop/esp32-cam-9002"><img itemprop="image" src="/web/image/product.template/9002/image_512/CAM"/>
  <span class="o_ribbon">Out of stock</span></a></div>
  <div class="o_wsale_product_information"><h6 class="o_wsale_products_item_title"><a itemprop="name" href="/shop/esp32-cam-9002">ESP32-CAM with OV2640 Camera</a></h6>
  <div class="product_price"><span class="h6"><span class="oe_currency_value">1,050.00</span> EGP</span></div></div>
</form></div>
</div></body></html>
"""

_ITEMLIST = {
    "@context": "https://schema.org", "@type": "ItemList", "name": "Search results for \"esp32\"",
    "numberOfItems": 2,
    "itemListElement": [
        {"@type": "ListItem", "position": 1, "item": {
            "@type": "Product",
            "name": "ESP32-32D Development Board with GPIO Expansion Wifi Module USB Type-C 38PIN DevKitC",
            "url": "https://electra.store/products/esp32-32d-development-board-with-gpio-expansion",
            "image": "https://electra.store/storage/40090/01M54.jpg",
            "sku": "\tSA- 25590",
            "offers": {"@type": "Offer", "price": "380.00", "priceCurrency": "EGP",
                       "availability": "https://schema.org/OutOfStock",
                       "url": "https://electra.store/products/esp32-32d-development-board-with-gpio-expansion"}}},
        {"@type": "ListItem", "position": 2, "item": {
            "@type": "Product",
            "name": "ESP32 Development Board WiFi and Bluetooth 30 Pin Micro USB",
            "url": "https://electra.store/products/esp32-development-board-wifi-and-bluetooth-30-pin-micro-usb",
            "image": ["https://electra.store/storage/1/a.jpg"],
            "offers": {"@type": "Offer", "price": "265.00", "priceCurrency": "EGP",
                       "availability": "https://schema.org/InStock"}}},
    ],
}
JSONLD_PAGE = (
    "<html><head><script type=\"application/ld+json\">"
    + json.dumps(_ITEMLIST)
    + "</script><script type=\"application/ld+json\">{\"@type\":\"BreadcrumbList\"}</script></head>"
    "<body>...</body></html>"
)

AMAZON_PAGE = """
<html><body><div class="s-main-slot">
<div data-asin="B0TEST0001" data-component-type="s-search-result" class="s-result-item">
  <img class="s-image" src="https://m.media-amazon.com/images/I/esp32.jpg"/>
  <a class="a-link-normal" href="/ESP32-Development-Board/dp/B0TEST0001/ref=sr_1_1"><h2 aria-label="ESP32 Development Board WiFi Bluetooth Dual Core ESP-WROOM-32 CP2102"><span>ESP32 Development Board WiFi Bluetooth Dual Core ESP-WROOM-32 CP2102</span></h2></a>
  <span class="a-price"><span class="a-offscreen">EGP 449.00</span><span aria-hidden="true">449</span></span>
  <span class="a-price a-text-price"><span class="a-offscreen">EGP 599.00</span></span>
</div>
<div data-asin="B0SPONS001" data-component-type="s-search-result">
  <span class="puis-sponsored-label-text">Sponsored</span>
  <h2><span>ESP32 Sponsored Kit</span></h2>
  <span class="a-price"><span class="a-offscreen">EGP 999.00</span></span>
</div>
<div data-asin="" data-component-type="s-search-result"><h2>Empty asin</h2></div>
</div></body></html>
"""

AMAZON_CAPTCHA = "<html><body><h4>Type the characters you see in this image:</h4><form action='/errors/validateCaptcha'></form></body></html>"
