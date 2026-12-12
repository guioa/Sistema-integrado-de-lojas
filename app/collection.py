import hashlib
import logging
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors import get_adapters
from app.collectors.base import Offer, StoreAdapter
from app.config import Settings
from app.coupons import best_coupon, to_rule
from app.matching import canonical_gtin, title_similarity
from app.models import Listing, PriceSnapshot, Product, WatchItem
from app.pricing import build_breakdown, estimate_tax

log = logging.getLogger(__name__)


def pick_best_offer(offers: list[Offer], product: Product, settings: Settings) -> Offer | None:
    """Escolhe a oferta mais barata que realmente corresponde ao produto."""
    candidates: list[tuple[float, Offer]] = []
    for offer in offers:
        if product.ean and offer.ean:
            if canonical_gtin(offer.ean) != product.ean:
                continue
            score = 100.0
        else:
            score = title_similarity(product.name, offer.title)
        if score >= settings.fuzzy_threshold:
            candidates.append((score, offer))
    if not candidates:
        return None
    return min(candidates, key=lambda pair: pair[1].price)[1]


def _get_or_create_listing(session: Session, product: Product, offer: Offer) -> Listing:
    sku = offer.sku or hashlib.sha1(offer.url.encode("utf-8")).hexdigest()[:16]
    listing = session.scalar(
        select(Listing).where(Listing.store == offer.store, Listing.store_sku == sku)
    )
    if listing is None:
        listing = Listing(
            product_id=product.id,
            store=offer.store,
            store_sku=sku,
            url=offer.url,
            title=offer.title,
        )
        session.add(listing)
        session.flush()
    listing.url = offer.url or listing.url
    listing.title = offer.title or listing.title
    listing.available = offer.available
    listing.last_seen_at = datetime.now(timezone.utc)
    return listing


async def record_offer(
    session: Session,
    adapter: StoreAdapter,
    offer: Offer,
    product: Product,
    cep: str,
    settings: Settings,
) -> PriceSnapshot:
    """Grava um snapshot com o preço total (cupom + frete + imposto)."""
    listing = _get_or_create_listing(session, product, offer)

    shipping = offer.shipping
    if shipping is None:
        quote = await adapter.shipping(offer, cep)
        shipping = quote.cost if quote else None

    coupon = best_coupon(session, offer.store, offer.price, shipping or Decimal("0"))
    tax = estimate_tax(
        offer.store,
        offer.price,
        settings.imported_store_set,
        settings.import_tax_pct,
        settings.icms_pct,
    )
    breakdown = build_breakdown(offer.price, shipping or Decimal("0"), to_rule(coupon), tax)

    snapshot = PriceSnapshot(
        listing_id=listing.id,
        price=breakdown.price,
        list_price=offer.list_price,
        coupon_code=coupon.code if coupon else None,
        coupon_discount=breakdown.coupon_discount,
        shipping_cost=shipping,
        tax_estimate=breakdown.tax_estimate,
        total=breakdown.total,
        available=offer.available,
    )
    session.add(snapshot)
    return snapshot


async def collect_product(
    session: Session,
    product: Product,
    settings: Settings,
    adapters: dict[str, StoreAdapter] | None = None,
) -> int:
    """Coleta ofertas do produto em todas as lojas e registra snapshots."""
    adapters = adapters or get_adapters(settings)
    watch = session.scalar(
        select(WatchItem).where(WatchItem.product_id == product.id, WatchItem.active.is_(True))
    )
    cep = watch.cep if watch and watch.cep else settings.cep
    recorded = 0
    for adapter in adapters.values():
        try:
            offers = await adapter.search(product.name)
        except Exception:  # noqa: BLE001 - uma loja fora do ar não deve parar as outras
            log.exception("Falha ao buscar ofertas em %s", adapter.name)
            continue
        best = pick_best_offer(offers, product, settings)
        if best is None:
            log.info("Nenhuma oferta correspondente em %s", adapter.name)
            continue
        await record_offer(session, adapter, best, product, cep, settings)
        recorded += 1
    session.commit()
    return recorded


async def collect_watchlist(
    session: Session, settings: Settings, adapters: dict[str, StoreAdapter] | None = None
) -> int:
    adapters = adapters or get_adapters(settings)
    total = 0
    watches = session.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
    for watch in watches:
        total += await collect_product(session, watch.product, settings, adapters)
    return total
