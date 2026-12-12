from app.collectors.aliexpress import AliExpressAdapter
from app.collectors.amazon import AmazonAdapter
from app.collectors.americanas import AmericanasAdapter
from app.collectors.base import Offer, ShippingQuote, StoreAdapter
from app.collectors.browser import playwright_available
from app.collectors.kabum import KabumAdapter
from app.collectors.mercadolivre import MercadoLivreAdapter
from app.collectors.vtex import VtexAdapter
from app.config import Settings


def get_adapters(settings: Settings, session=None) -> dict[str, StoreAdapter]:
    """Adaptadores das lojas implementadas.

    Com sessão do banco, o token do Mercado Livre é renovado automaticamente
    quando expira (OAuth). Pendentes (Fase 2): Shopee, Magazine Luiza,
    Casas Bahia e Fast Shop.
    """
    ml_token = settings.ml_access_token
    if session is not None:
        from app.ml_auth import get_valid_access_token

        ml_token = get_valid_access_token(session, settings) or ml_token
    adapters: dict[str, StoreAdapter] = {
        "mercadolivre": MercadoLivreAdapter(
            access_token=ml_token, timeout=settings.request_timeout
        ),
        "americanas": AmericanasAdapter(
            timeout=settings.request_timeout, user_agent=settings.user_agent
        ),
        "carrefour": VtexAdapter(
            "carrefour",
            "https://www.carrefour.com.br",
            timeout=settings.request_timeout,
            user_agent=settings.user_agent,
        ),
        "kabum": KabumAdapter(
            timeout=settings.request_timeout, user_agent=settings.user_agent
        ),
        "aliexpress": AliExpressAdapter(
            timeout=settings.request_timeout, user_agent=settings.user_agent
        ),
    }
    if playwright_available():
        adapters["amazon"] = AmazonAdapter(user_agent=settings.user_agent)
    return adapters


__all__ = ["Offer", "ShippingQuote", "StoreAdapter", "get_adapters"]
