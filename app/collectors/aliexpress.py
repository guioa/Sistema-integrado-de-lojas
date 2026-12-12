"""AliExpress via JSON embutido na página de busca."""

import json
from decimal import Decimal
from urllib.parse import quote

import httpx

from app.collectors.base import Offer, StoreAdapter

BASE_URL = "https://pt.aliexpress.com"


class AliExpressAdapter(StoreAdapter):
    name = "aliexpress"

    def __init__(self, timeout: float = 20.0, user_agent: str = "") -> None:
        self.timeout = timeout
        self.user_agent = user_agent

    async def search(self, query: str) -> list[Offer]:
        slug = "-".join(query.split())
        headers = {"User-Agent": self.user_agent} if self.user_agent else {}
        async with httpx.AsyncClient(
            timeout=self.timeout, follow_redirects=True, headers=headers
        ) as client:
            response = await client.get(f"{BASE_URL}/w/wholesale-{quote(slug)}.html")
            response.raise_for_status()
            html = response.text
        return offers_from_aliexpress_html(html)


def extract_json_object(text: str, start: int) -> str | None:
    """Extrai o objeto JSON balanceado que começa em text[start] == '{'."""
    if start < 0 or start >= len(text) or text[start] != "{":
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def offers_from_aliexpress_html(html: str) -> list[Offer]:
    marker = html.find('"itemList":')
    if marker < 0:
        return []
    brace = html.find("{", marker)
    raw = extract_json_object(html, brace)
    if raw is None:
        return []
    try:
        content = json.loads(raw).get("content") or []
    except json.JSONDecodeError:
        return []

    offers: list[Offer] = []
    for item in content:
        price = ((item.get("prices") or {}).get("salePrice") or {}).get("minPrice")
        if not price:
            continue
        title_obj = item.get("title") or {}
        product_id = item.get("productId")
        image_url = (item.get("image") or {}).get("imgUrl")
        if image_url and image_url.startswith("//"):
            image_url = f"https:{image_url}"
        offers.append(
            Offer(
                store="aliexpress",
                title=title_obj.get("displayTitle") or title_obj.get("seoTitle") or "",
                url=f"{BASE_URL}/item/{product_id}.html",
                price=Decimal(str(price)),
                sku=str(product_id or ""),
                available=True,
                image_url=image_url,
            )
        )
    return offers
