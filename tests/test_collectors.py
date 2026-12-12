import json
from decimal import Decimal

from app.collectors.aliexpress import (
    extract_json_object,
    offers_from_aliexpress_html,
)
from app.collectors.amazon import offers_from_amazon_html
from app.collectors.americanas import offers_from_americanas
from app.collectors.kabum import offers_from_kabum_catalog, offers_from_kabum_html


def _americanas_payload():
    return {
        "data": {
            "search": {
                "products": {
                    "edges": [
                        {
                            "node": {
                                "name": "Geladeira Teste 400L",
                                "link": "/geladeira-teste-400l/p",
                                "gtin": "7894900011517",
                                "sku": "123",
                                "offers": {
                                    "lowPrice": 1999.9,
                                    "offers": [
                                        {
                                            "availability": "https://schema.org/InStock",
                                            "listPrice": 2499.9,
                                        }
                                    ],
                                },
                            }
                        },
                        {
                            "node": {
                                "name": "Sem preco",
                                "link": "/x/p",
                                "offers": {"lowPrice": None},
                            }
                        },
                    ]
                }
            }
        }
    }


def test_americanas_mapping():
    offers = offers_from_americanas(_americanas_payload())
    assert len(offers) == 1
    offer = offers[0]
    assert offer.store == "americanas"
    assert offer.price == Decimal("1999.9")
    assert offer.list_price == Decimal("2499.9")
    assert offer.ean == "07894900011517"
    assert offer.url == "https://www.americanas.com.br/geladeira-teste-400l/p"
    assert offer.available is True


def _kabum_catalog():
    return {
        "data": [
            {
                "code": 946211,
                "name": "Frigobar Teste",
                "friendlyName": "frigobar-teste",
                "price": 1510,
                "priceWithDiscount": 1359,
                "oldPrice": 0,
                "available": True,
            }
        ]
    }


def test_kabum_catalog_mapping():
    offers = offers_from_kabum_catalog(_kabum_catalog())
    assert len(offers) == 1
    offer = offers[0]
    assert offer.price == Decimal("1359")
    assert offer.list_price is None
    assert offer.url == "https://www.kabum.com.br/produto/946211/frigobar-teste"
    assert offer.available is True


def test_kabum_html_extraction():
    next_data = {
        "props": {"pageProps": {"data": json.dumps({"catalogServer": _kabum_catalog()})}}
    }
    html = (
        "<html><body><script id=\"__NEXT_DATA__\" type=\"application/json\">"
        f"{json.dumps(next_data)}</script></body></html>"
    )
    offers = offers_from_kabum_html(html)
    assert len(offers) == 1
    assert offers[0].sku == "946211"


def test_kabum_html_extraction_accepts_dict_data():
    next_data = {"props": {"pageProps": {"data": {"catalogServer": _kabum_catalog()}}}}
    html = (
        "<html><body><script id=\"__NEXT_DATA__\" type=\"application/json\">"
        f"{json.dumps(next_data)}</script></body></html>"
    )
    offers = offers_from_kabum_html(html)
    assert len(offers) == 1


def test_aliexpress_html_extraction():
    item_list = {
        "content": [
            {
                "productId": "1005011710278338",
                "title": {"displayTitle": "Geladeira Teste"},
                "prices": {"salePrice": {"minPrice": 3994.21}},
            },
            {"productId": "2", "title": {"displayTitle": "Sem preco"}, "prices": {}},
        ]
    }
    html = f"<script>window.x = {{\"itemList\":{json.dumps(item_list)}}};</script>"
    offers = offers_from_aliexpress_html(html)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.price == Decimal("3994.21")
    assert offer.url == "https://pt.aliexpress.com/item/1005011710278338.html"
    assert offer.title == "Geladeira Teste"


def test_aliexpress_extract_json_object():
    text = 'xx {"a": {"b": "}"}} yy'
    start = text.find("{")
    assert extract_json_object(text, start) == '{"a": {"b": "}"}}'
    assert extract_json_object("sem chaves", 0) is None


def test_amazon_html_mapping():
    html = """
    <div data-component-type="s-search-result" data-asin="B0123ABC">
      <h2>Geladeira Teste 400L</h2>
      <span class="a-price"><span class="a-offscreen">R$ 2.146,90</span></span>
      <span class="a-text-price"><span class="a-offscreen">R$ 2.259,90</span></span>
    </div>
    <div data-component-type="s-search-result" data-asin="SEMPRECO">
      <h2>Sem preco</h2>
    </div>
    """
    offers = offers_from_amazon_html(html)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.store == "amazon"
    assert offer.price == Decimal("2146.90")
    assert offer.list_price == Decimal("2259.90")
    assert offer.url == "https://www.amazon.com.br/dp/B0123ABC"
    assert offer.sku == "B0123ABC"
    assert offer.available is True
