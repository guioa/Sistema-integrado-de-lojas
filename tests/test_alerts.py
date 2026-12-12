from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from app.alerts import check_watch_item, run_alert_check
from app.config import Settings
from app.models import Alert, Listing, PriceSnapshot, Product, WatchItem


def _settings(**overrides) -> Settings:
    values = {"_env_file": None, "telegram_bot_token": "", "telegram_chat_id": ""}
    values.update(overrides)
    return Settings(**values)


def _add_snapshot(session, product, store, total, captured_at=None):
    suffix = uuid4().hex[:8]
    listing = Listing(
        product=product,
        store=store,
        store_sku=f"{store}-{suffix}",
        url=f"https://{store}.example/{suffix}",
        title=product.name,
    )
    session.add(listing)
    session.flush()
    snapshot = PriceSnapshot(
        listing_id=listing.id,
        price=total,
        total=total,
        captured_at=captured_at or datetime.now(timezone.utc),
    )
    session.add(snapshot)
    return snapshot


def _product_with_watch(session):
    product = Product(name="Geladeira Teste 400L")
    session.add(product)
    session.flush()
    watch = WatchItem(product_id=product.id)
    session.add(watch)
    return product, watch


def test_discrepancy_alert(session):
    product, watch = _product_with_watch(session)
    _add_snapshot(session, product, "loja-a", Decimal("1000"))
    _add_snapshot(session, product, "loja-b", Decimal("1500"))
    session.commit()

    alerts = check_watch_item(session, watch, _settings())
    assert any(alert.rule == "discrepancia" for alert in alerts)


def test_no_discrepancy_when_close(session):
    product, watch = _product_with_watch(session)
    _add_snapshot(session, product, "loja-a", Decimal("1000"))
    _add_snapshot(session, product, "loja-b", Decimal("1100"))
    session.commit()

    alerts = check_watch_item(session, watch, _settings())
    assert not any(alert.rule == "discrepancia" for alert in alerts)


def test_historical_minimum_alert(session):
    product, watch = _product_with_watch(session)
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    _add_snapshot(session, product, "loja-a", Decimal("2000"), captured_at=yesterday)
    _add_snapshot(session, product, "loja-a", Decimal("1000"))
    _add_snapshot(session, product, "loja-b", Decimal("1000"))
    session.commit()

    alerts = check_watch_item(session, watch, _settings())
    assert any(alert.rule == "minimo_historico" for alert in alerts)


def test_cooldown_avoids_duplicate_alerts(session):
    product, _watch = _product_with_watch(session)
    _add_snapshot(session, product, "loja-a", Decimal("1000"))
    _add_snapshot(session, product, "loja-b", Decimal("1500"))
    session.commit()

    first = run_alert_check(session, _settings())
    second = run_alert_check(session, _settings())
    stored = session.scalar(select(func.count()).select_from(Alert))
    assert first >= 1
    assert second == 0
    assert stored == first
