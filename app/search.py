"""Busca unificada de ofertas em todas as lojas configuradas."""

import asyncio
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.collectors import get_adapters
from app.config import Settings
from app.matching import title_similarity

MAX_OFFERS_PER_STORE = 8


@dataclass
class SearchRow:
    store: str
    title: str
    price: float
    ean: str
    available: bool
    similarity: float
    url: str
    image: str


async def search_all(session: Session, settings: Settings, query: str) -> list[SearchRow]:
    """Consulta todas as lojas em paralelo, ignorando lojas que falharem."""
    adapters = get_adapters(settings, session)
    results = await asyncio.gather(
        *(adapter.search(query) for adapter in adapters.values()),
        return_exceptions=True,
    )
    rows: list[SearchRow] = []
    for result in results:
        if isinstance(result, BaseException):
            continue
        for offer in result[:MAX_OFFERS_PER_STORE]:
            rows.append(
                SearchRow(
                    store=offer.store,
                    title=offer.title,
                    price=float(offer.price),
                    ean=offer.ean or "",
                    available=offer.available,
                    similarity=round(title_similarity(query, offer.title), 1),
                    url=offer.url,
                    image=offer.image_url or "",
                )
            )
    return rows
