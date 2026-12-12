"""KaBuM via catálogo embutido na página de busca (Next.js)."""

import json
from decimal import Decimal
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from app.collectors.base import Offer, StoreAdapter

BASE_URL = "https://www.kabum.com.br"


class KabumAdapter(StoreAdapter):
    name = "kabum"

    def __init__(self, timeout: float = 20.0, user_agent: str = "") -> None:
        self.timeout = timeout
        self.user_agent = user_agent

    async def search(self, query: str) -> list[Offer]:
        headers = {"User-Agent": self.user_agent} if self.user_agent else {}
        async with httpx.AsyncClient(
            timeout=self.timeout, follow_redirects=True, headers=headers
        ) as client:
            response = await client.get(f"{BASE_URL}/busca/{quote(query)}")
            if response.status_code == 404:
                return []
            response.raise_for_status()
            html = response.text
        return offers_from_kabum_html(html)


def offers_from_kabum_html(html: str) -> list[Offer]:
    soup = BeautifulSoup(html, "lxml")
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return []
    page_props = json.loads(script.string).get("props", {}).get("pageProps", {})
    raw = page_props.get("data")
    if not raw:
        return []
    if isinstance(raw, str):
        raw = json.loads(raw)
    catalog = raw.get("catalogServer", {})
    return offers_from_kabum_catalog(catalog)


def offers_from_kabum_catalog(catalog: dict) -> list[Offer]:
    offers: list[Offer] = []
    for item in catalog.get("data") or []:
        price = item.get("priceWithDiscount") or item.get("price")
        if not price:
            continue
        code = item.get("code")
        friendly = item.get("friendlyName") or ""
        url = f"{BASE_URL}/produto/{code}" + (f"/{friendly}" if friendly else "")
        old_price = item.get("oldPrice") or 0
        images = item.get("images") or []
        image_url = item.get("thumbnail")
        if not image_url and images:
            first_image = images[0]
            image_url = first_image if isinstance(first_image, str) else first_image.get("url")
        offers.append(
            Offer(
                store="kabum",
                title=item.get("name") or "",
                url=url,
                price=Decimal(str(price)),
                list_price=Decimal(str(old_price)) if old_price else None,
                sku=str(code or ""),
                available=bool(item.get("available")),
                image_url=image_url,
            )
        )
    return offers
