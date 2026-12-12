"""Catálogo curado de buscas populares e descoberta de novos produtos."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.matching import normalize_title
from app.models import Product, WatchItem

CATALOG: list[dict[str, str]] = [
    {"query": "geladeira frost free inox", "category": "eletrodomestico"},
    {"query": "air fryer 5 litros", "category": "eletrodomestico"},
    {"query": "maquina de lavar 11kg", "category": "eletrodomestico"},
    {"query": "micro-ondas 30 litros", "category": "eletrodomestico"},
    {"query": "fogao 5 bocas", "category": "eletrodomestico"},
    {"query": "robo aspirador", "category": "eletrodomestico"},
    {"query": "televisao 50 polegadas 4k", "category": "tech"},
    {"query": "notebook 16gb ssd", "category": "tech"},
    {"query": "fone bluetooth", "category": "tech"},
    {"query": "smartphone 256gb", "category": "tech"},
    {"query": "monitor 24 polegadas", "category": "tech"},
    {"query": "cafeteira expresso", "category": "eletrodomestico"},
]


def catalog_queries(category: str | None = None) -> list[str]:
    return [
        item["query"]
        for item in CATALOG
        if category is None or item["category"] == category
    ]


def catalog_category(query: str) -> str | None:
    for item in CATALOG:
        if item["query"] == query:
            return item["category"]
    return None


def is_catalogued(session: Session, query: str) -> bool:
    """Já existe produto monitorado com o mesmo nome normalizado?"""
    normalized = normalize_title(query)
    names = session.scalars(select(Product.name)).all()
    return any(normalize_title(name) == normalized for name in names)


def add_catalog_product(session: Session, query: str) -> Product | None:
    """Adiciona produto + watch do catálogo se ainda não existir."""
    if is_catalogued(session, query):
        return None
    product = Product(name=query, category=catalog_category(query))
    session.add(product)
    session.flush()
    session.add(WatchItem(product_id=product.id))
    session.commit()
    return product


async def discover_and_collect(
    session: Session, settings: Settings, queries: list[str]
) -> tuple[int, int]:
    """Adiciona produtos novos do catálogo e coleta ofertas.

    Retorna (produtos novos, ofertas registradas).
    """
    from app.collection import collect_product
    from app.collectors import get_adapters

    adapters = get_adapters(settings, session)
    added = collected = 0
    for query in queries:
        product = add_catalog_product(session, query)
        if product is None:
            continue
        added += 1
        collected += await collect_product(session, product, settings, adapters)
    return added, collected
