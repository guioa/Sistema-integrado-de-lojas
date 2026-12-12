import json
from decimal import Decimal

import httpx
from bs4 import BeautifulSoup

from app.collectors.base import Offer, StoreAdapter
from app.matching import canonical_gtin


class VtexAdapter(StoreAdapter):
    """Adaptador genérico para lojas na plataforma VTEX.

    Usa o catálogo público da VTEX para busca e o JSON-LD da página para
    recarregar uma oferta específica.
    """

    def __init__(
        self, name: str, base_url: str, timeout: float = 20.0, user_agent: str = ""
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.user_agent = user_agent

    async def search(self, query: str) -> list[Offer]:
        headers = {"User-Agent": self.user_agent} if self.user_agent else {}
        async with httpx.AsyncClient(
            timeout=self.timeout, follow_redirects=True, headers=headers
        ) as client:
            # Busca inteligente (VTEX IO): pública e usada pela própria vitrine.
            response = await client.get(
                f"{self.base_url}/api/io/_v/api/intelligent-search/product_search/",
                params={"query": query, "count": 10},
            )
            products: list = []
            if response.status_code == 200:
                products = response.json().get("products", [])
            if not products:
                # Fallback: catálogo clássico da VTEX.
                fallback = await client.get(
                    f"{self.base_url}/api/catalog_system/pub/products/search",
                    params={"ft": query, "_from": 0, "_to": 9},
                )
                if fallback.status_code == 200:
                    data = fallback.json()
                    products = data if isinstance(data, list) else []
        return _offers_from_products(self.name, self.base_url, products)

    async def fetch(self, url: str) -> Offer | None:
        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
        return _offer_from_json_ld(self.name, url, response.text)


def _offers_from_products(store: str, base_url: str, products: list) -> list[Offer]:
    offers: list[Offer] = []
    for product in products if isinstance(products, list) else []:
        title = product.get("productName", "")
        link = product.get("link", "")
        if link and link.startswith("/"):
            link = f"{base_url}{link}"
        for item in product.get("items", []):
            images = item.get("images") or []
            image_url = (
                images[0].get("imageUrl")
                if images and isinstance(images[0], dict)
                else None
            )
            for seller in item.get("sellers", []):
                data = seller.get("commertialOffer", {})
                price = data.get("Price")
                if not price:
                    continue
                offers.append(
                    Offer(
                        store=store,
                        title=title or item.get("name", ""),
                        url=link,
                        price=Decimal(str(price)),
                        list_price=(
                            Decimal(str(data["ListPrice"])) if data.get("ListPrice") else None
                        ),
                        ean=canonical_gtin(item.get("ean")),
                        sku=str(item.get("itemId") or ""),
                        available=data.get("AvailableQuantity", 0) > 0,
                        image_url=image_url,
                    )
                )
    return offers


def _offer_from_json_ld(store: str, url: str, html: str) -> Offer | None:
    soup = BeautifulSoup(html, "lxml")
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue
            offers = node.get("offers")
            if isinstance(offers, list):
                offers = offers[0] if offers else None
            if not isinstance(offers, dict):
                continue
            price = offers.get("price") or offers.get("lowPrice")
            if price is None:
                continue
            return Offer(
                store=store,
                title=node.get("name", ""),
                url=url,
                price=Decimal(str(price)),
                ean=canonical_gtin(
                    node.get("gtin13") or node.get("gtin14") or node.get("gtin")
                ),
                sku=str(node.get("sku") or ""),
                available="OutOfStock" not in str(offers.get("availability", "")),
            )
    return None
