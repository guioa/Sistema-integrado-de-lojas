from decimal import Decimal

from app.collection import pick_best_offer
from app.collectors.base import Offer
from app.config import Settings
from app.models import Product


def _settings() -> Settings:
    return Settings(_env_file=None)


def _offer(price: str, available: bool = True) -> Offer:
    return Offer(
        store="loja",
        title="Geladeira Frost Free 400L Inox",
        url="https://loja.example/1",
        price=Decimal(price),
        available=available,
    )


def test_pick_best_offer_prefers_available():
    product = Product(name="Geladeira Frost Free 400L Inox")
    offers = [_offer("500", available=False), _offer("800", available=True)]
    best = pick_best_offer(offers, product, _settings())
    assert best is not None
    assert best.price == Decimal("800")


def test_pick_best_offer_falls_back_to_unavailable():
    product = Product(name="Geladeira Frost Free 400L Inox")
    offers = [_offer("500", available=False), _offer("800", available=False)]
    best = pick_best_offer(offers, product, _settings())
    assert best is not None
    assert best.price == Decimal("500")


def test_pick_best_offer_ignores_non_matching_title():
    product = Product(name="Geladeira Frost Free 400L Inox")
    offers = [
        Offer(
            store="loja",
            title="Fone Bluetooth Sony",
            url="https://loja.example/2",
            price=Decimal("100"),
        )
    ]
    assert pick_best_offer(offers, product, _settings()) is None
