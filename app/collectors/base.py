from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Offer:
    """Oferta normalizada de uma loja."""

    store: str
    title: str
    url: str
    price: Decimal
    list_price: Decimal | None = None
    ean: str | None = None
    sku: str | None = None
    available: bool = True
    shipping: Decimal | None = None
    coupon_code: str | None = None
    image_url: str | None = None


@dataclass
class ShippingQuote:
    cost: Decimal
    estimated_days: int | None = None


class StoreAdapter(ABC):
    """Interface comum que todo adaptador de loja implementa."""

    name: str

    @abstractmethod
    async def search(self, query: str) -> list[Offer]:
        """Busca ofertas para o termo informado."""

    async def fetch(self, url: str) -> Offer | None:
        """Recarrega uma oferta a partir da URL do anúncio."""
        return None

    async def shipping(self, offer: Offer, cep: str) -> ShippingQuote | None:
        """Cota o frete para o CEP. None quando a loja não permite cotar."""
        return None
