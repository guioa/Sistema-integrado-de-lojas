"""Amazon BR via navegador headless (a busca bloqueia HTTP simples)."""

from urllib.parse import quote

from bs4 import BeautifulSoup

from app.collectors.base import Offer, StoreAdapter
from app.collectors.browser import fetch_html
from app.pricing import parse_brl

BASE_URL = "https://www.amazon.com.br"


class AmazonAdapter(StoreAdapter):
    name = "amazon"

    def __init__(
        self, user_agent: str = "", wait_ms: int = 4_000, timeout_ms: int = 90_000
    ) -> None:
        self.user_agent = user_agent
        self.wait_ms = wait_ms
        self.timeout_ms = timeout_ms

    async def search(self, query: str) -> list[Offer]:
        html = await fetch_html(
            f"{BASE_URL}/s?k={quote(query)}",
            user_agent=self.user_agent,
            wait_ms=self.wait_ms,
            timeout_ms=self.timeout_ms,
        )
        return offers_from_amazon_html(html)


def offers_from_amazon_html(html: str) -> list[Offer]:
    soup = BeautifulSoup(html, "lxml")
    offers: list[Offer] = []
    for card in soup.select('div[data-component-type="s-search-result"]'):
        asin = card.get("data-asin")
        title_el = card.select_one("h2")
        price_el = card.select_one(".a-price .a-offscreen")
        if not (asin and title_el and price_el):
            continue
        price = parse_brl(price_el.get_text())
        if price is None:
            continue
        old_el = card.select_one(".a-text-price .a-offscreen")
        old_price = parse_brl(old_el.get_text()) if old_el else None
        image_el = card.select_one("img.s-image")
        offers.append(
            Offer(
                store="amazon",
                title=title_el.get_text(" ", strip=True),
                url=f"{BASE_URL}/dp/{asin}",
                price=price,
                list_price=old_price,
                sku=asin,
                available="Indispon" not in card.get_text(),
                image_url=image_el.get("src") if image_el else None,
            )
        )
    return offers
