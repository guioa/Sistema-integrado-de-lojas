"""Americanas via GraphQL pública da vitrine (VTEX)."""

import json
from decimal import Decimal

import httpx

from app.collectors.base import Offer, StoreAdapter
from app.matching import canonical_gtin

BASE_URL = "https://www.americanas.com.br"
GRAPHQL_URL = f"{BASE_URL}/api/graphql"
OPERATION = "ClientManyProductsQueryWithSearchId"
OPERATION_HASH = "cb154b9b1216966884f4d325dd7f61928dc3a7ec"


class AmericanasAdapter(StoreAdapter):
    name = "americanas"

    def __init__(self, timeout: float = 20.0, user_agent: str = "") -> None:
        self.timeout = timeout
        self.user_agent = user_agent

    async def search(self, query: str) -> list[Offer]:
        variables = {
            "first": 24,
            "after": "0",
            "sort": "orders_desc",
            "term": query,
            "selectedFacets": [
                {"key": "channel", "value": '{"salesChannel":"1","regionId":""}'},
                {"key": "locale", "value": "pt-BR"},
            ],
        }
        params = {
            "operationName": OPERATION,
            "operationHash": OPERATION_HASH,
            "variables": json.dumps(variables, separators=(",", ":")),
        }
        headers = {"User-Agent": self.user_agent} if self.user_agent else {}
        async with httpx.AsyncClient(
            timeout=self.timeout, follow_redirects=True, headers=headers
        ) as client:
            response = await client.get(GRAPHQL_URL, params=params)
            response.raise_for_status()
            payload = response.json()
        return offers_from_americanas(payload)


def offers_from_americanas(payload: dict) -> list[Offer]:
    search = (payload.get("data") or {}).get("search") or {}
    edges = (search.get("products") or {}).get("edges") or []
    offers: list[Offer] = []
    for edge in edges:
        node = edge.get("node") or {}
        offer_block = node.get("offers") or {}
        price = offer_block.get("lowPrice")
        if not price:
            continue
        variants = offer_block.get("offers") or [{}]
        first = variants[0] or {}
        available = any(
            "InStock" in str(variant.get("availability", "")) for variant in variants
        )
        link = node.get("link") or ""
        if link.startswith("/"):
            link = f"{BASE_URL}{link}"
        images = node.get("image") or []
        image_url = images[0].get("url") if images and isinstance(images[0], dict) else None
        offers.append(
            Offer(
                store="americanas",
                title=node.get("name") or node.get("nameComplete") or "",
                url=link,
                price=Decimal(str(price)),
                list_price=(
                    Decimal(str(first["listPrice"])) if first.get("listPrice") else None
                ),
                ean=canonical_gtin(node.get("gtin")),
                sku=str(node.get("sku") or node.get("id") or ""),
                available=available,
                image_url=image_url,
            )
        )
    return offers
