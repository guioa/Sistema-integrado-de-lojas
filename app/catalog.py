"""Catálogo curado de buscas populares e descoberta de novos produtos."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.matching import normalize_title, same_product_title
from app.models import Product, WatchItem

CATALOG: list[dict[str, str]] = [
    # eletrodomésticos
    {"query": "geladeira frost free inox", "category": "eletrodomestico"},
    {"query": "air fryer 5 litros", "category": "eletrodomestico"},
    {"query": "maquina de lavar 11kg", "category": "eletrodomestico"},
    {"query": "micro-ondas 30 litros", "category": "eletrodomestico"},
    {"query": "fogao 5 bocas", "category": "eletrodomestico"},
    {"query": "robo aspirador", "category": "eletrodomestico"},
    {"query": "ar condicionado 12000 btus", "category": "eletrodomestico"},
    {"query": "cafeteira expresso", "category": "eletrodomestico"},
    {"query": "liquidificador", "category": "eletrodomestico"},
    {"query": "ventilador", "category": "eletrodomestico"},
    {"query": "batedeira", "category": "eletrodomestico"},
    {"query": "ferro de passar roupa", "category": "eletrodomestico"},
    {"query": "purificador de agua", "category": "eletrodomestico"},
    {"query": "aspirador vertical", "category": "eletrodomestico"},
    {"query": "sanduicheira", "category": "eletrodomestico"},
    # tecnologia
    {"query": "televisao 50 polegadas 4k", "category": "tech"},
    {"query": "televisao 65 polegadas", "category": "tech"},
    {"query": "notebook 16gb ssd", "category": "tech"},
    {"query": "fone bluetooth", "category": "tech"},
    {"query": "fone de ouvido com cancelamento de ruido", "category": "tech"},
    {"query": "smartphone 256gb", "category": "tech"},
    {"query": "monitor 24 polegadas", "category": "tech"},
    {"query": "tablet 128gb", "category": "tech"},
    {"query": "smartwatch", "category": "tech"},
    {"query": "caixa de som bluetooth", "category": "tech"},
    {"query": "mouse gamer", "category": "tech"},
    {"query": "teclado mecanico", "category": "tech"},
    {"query": "ssd 1tb", "category": "tech"},
    {"query": "impressora multifuncional", "category": "tech"},
    {"query": "cadeira gamer", "category": "tech"},
    {"query": "placa de video", "category": "tech"},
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
    """Já existe produto monitorado equivalente (mesmo tipo, marca e medidas)?"""
    normalized = normalize_title(query)
    for product in session.scalars(select(Product)).all():
        if normalize_title(product.name) == normalized:
            return True
        if same_product_title(query, product.name):
            return True
    return False


def next_uncatalogued(session: Session, limit: int = 3) -> list[str]:
    """Próximas sugestões do catálogo que ainda não estão monitoradas."""
    pending: list[str] = []
    for query in catalog_queries():
        if is_catalogued(session, query):
            continue
        pending.append(query)
        if len(pending) >= limit:
            break
    return pending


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
