from app.collectors.base import Offer, ShippingQuote, StoreAdapter
from app.collectors.mercadolivre import MercadoLivreAdapter
from app.collectors.vtex import VtexAdapter
from app.config import Settings


def get_adapters(settings: Settings) -> dict[str, StoreAdapter]:
    """Adaptadores das lojas implementadas.

    Pendentes (Fase 2): Amazon BR, Shopee, Magazine Luiza, Casas Bahia,
    Americanas, AliExpress, KaBuM e Fast Shop.
    """
    return {
        "mercadolivre": MercadoLivreAdapter(
            access_token=settings.ml_access_token, timeout=settings.request_timeout
        ),
        "carrefour": VtexAdapter(
            "carrefour",
            "https://www.carrefour.com.br",
            timeout=settings.request_timeout,
            user_agent=settings.user_agent,
        ),
    }


__all__ = ["Offer", "ShippingQuote", "StoreAdapter", "get_adapters"]
