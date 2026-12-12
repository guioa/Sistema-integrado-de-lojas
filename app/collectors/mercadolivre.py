import re
from decimal import Decimal

import httpx

from app.collectors.base import Offer, ShippingQuote, StoreAdapter
from app.matching import canonical_gtin

_ITEM_ID_RE = re.compile(r"MLB-?(\d{6,})")


class MercadoLivreAdapter(StoreAdapter):
    """Mercado Livre via API oficial (api.mercadolibre.com)."""

    name = "mercadolivre"
    api = "https://api.mercadolibre.com"

    def __init__(self, access_token: str = "", timeout: float = 20.0) -> None:
        self.access_token = access_token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        return {}

    @staticmethod
    def _offer_from_item(item: dict) -> Offer | None:
        price = item.get("price")
        if price is None:
            return None
        shipping = item.get("shipping") or {}
        return Offer(
            store="mercadolivre",
            title=item.get("title", ""),
            url=item.get("permalink", ""),
            price=Decimal(str(price)),
            list_price=Decimal(str(item["original_price"])) if item.get("original_price") else None,
            ean=_ean_from_item(item),
            sku=item.get("id"),
            available=item.get("available_quantity", 1) > 0,
            shipping=Decimal("0") if shipping.get("free_shipping") else None,
            image_url=item.get("thumbnail"),
        )

    async def search(self, query: str) -> list[Offer]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.api}/sites/MLB/search",
                params={"q": query, "limit": 10},
                headers=self._headers(),
            )
            if response.status_code in (401, 403):
                raise RuntimeError(
                    "Mercado Livre recusou a busca: configure SIL_ML_ACCESS_TOKEN "
                    "(token de app em developers.mercadolivre.com.br)."
                )
            response.raise_for_status()
            results = response.json().get("results", [])
        offers = [self._offer_from_item(item) for item in results]
        return [offer for offer in offers if offer is not None]

    async def fetch(self, url: str) -> Offer | None:
        match = _ITEM_ID_RE.search(url)
        if not match:
            return None
        item_id = f"MLB{match.group(1)}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.api}/items/{item_id}", headers=self._headers()
            )
            response.raise_for_status()
            return self._offer_from_item(response.json())

    async def shipping(self, offer: Offer, cep: str) -> ShippingQuote | None:
        if offer.shipping is not None:
            return ShippingQuote(cost=offer.shipping)
        if not (self.access_token and offer.sku):
            return None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.api}/items/{offer.sku}/shipping_options",
                params={"zip_code": cep},
                headers=self._headers(),
            )
            if response.status_code != 200:
                return None
            options = response.json().get("options", [])
        if not options:
            return None
        option = options[0]
        delivery = option.get("estimated_delivery_time") or {}
        return ShippingQuote(
            cost=Decimal(str(option.get("cost", 0))),
            estimated_days=delivery.get("offset"),
        )


def _ean_from_item(item: dict) -> str | None:
    for attribute in item.get("attributes") or []:
        if attribute.get("id") in {"GTIN", "EAN", "UPC"}:
            gtin = canonical_gtin(attribute.get("value_name"))
            if gtin:
                return gtin
    return None
