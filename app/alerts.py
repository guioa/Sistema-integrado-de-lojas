from datetime import datetime, timedelta, timezone
from decimal import Decimal
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Alert, Listing, PriceSnapshot, WatchItem
from app.notifier import send_telegram


def latest_snapshots_by_store(session: Session, product_id: int) -> dict[str, PriceSnapshot]:
    """Último snapshot disponível de cada loja para o produto."""
    rows = session.execute(
        select(Listing.store, PriceSnapshot)
        .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
        .where(Listing.product_id == product_id, PriceSnapshot.available.is_(True))
        .order_by(PriceSnapshot.captured_at.desc())
    ).all()
    latest: dict[str, PriceSnapshot] = {}
    for store, snapshot in rows:
        latest.setdefault(store, snapshot)
    return latest


def historical_min_total(session: Session, product_id: int) -> Decimal | None:
    """Menor total já registrado, ignorando o snapshot mais recente de cada loja."""
    latest_ids = [snapshot.id for snapshot in latest_snapshots_by_store(session, product_id).values()]
    query = (
        select(func.min(PriceSnapshot.total))
        .join(Listing, Listing.id == PriceSnapshot.listing_id)
        .where(Listing.product_id == product_id)
    )
    if latest_ids:
        query = query.where(PriceSnapshot.id.notin_(latest_ids))
    return session.scalar(query)


def _in_cooldown(session: Session, product_id: int, rule: str, hours: int) -> bool:
    if hours <= 0:
        return False
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    count = session.scalar(
        select(func.count())
        .select_from(Alert)
        .where(
            Alert.product_id == product_id,
            Alert.rule == rule,
            Alert.created_at >= since,
        )
    )
    return bool(count)


def _new_alert(
    product_id: int,
    rule: str,
    message: str,
    payload: dict,
) -> Alert:
    return Alert(product_id=product_id, rule=rule, message=message, payload=payload)


def check_watch_item(session: Session, watch: WatchItem, settings: Settings) -> list[Alert]:
    """Aplica as regras de alerta para um item monitorado. Retorna alertas criados."""
    product = watch.product
    latest = latest_snapshots_by_store(session, product.id)
    totals = {store: snapshot.total for store, snapshot in latest.items()}
    created: list[Alert] = []

    if len(totals) >= 2:
        median_total = median(totals.values())
        cheapest_store, cheapest_total = min(totals.items(), key=lambda item: item[1])

        discrepancy_cut = median_total * (Decimal("1") - Decimal(str(settings.discrepancy_pct)) / Decimal("100"))
        if (
            median_total > 0
            and cheapest_total <= discrepancy_cut
            and not _in_cooldown(session, product.id, "discrepancia", settings.alert_cooldown_hours)
        ):
            savings = median_total - cheapest_total
            pct = savings / median_total * Decimal("100")
            message = (
                f"[Discrepância de preço] {product.name}\n"
                f"Mais barato: {cheapest_store} por R$ {cheapest_total:.2f}\n"
                f"Mediana das lojas: R$ {median_total:.2f}\n"
                f"Economia estimada: R$ {savings:.2f} ({pct:.1f}% abaixo da mediana)"
            )
            created.append(
                _new_alert(
                    product.id,
                    "discrepancia",
                    message,
                    {
                        "cheapest_store": cheapest_store,
                        "cheapest_total": str(cheapest_total),
                        "median_total": str(median_total),
                    },
                )
            )

        history = historical_min_total(session, product.id)
        history_cut = (
            history * (Decimal("1") - Decimal(str(settings.historical_drop_pct)) / Decimal("100"))
            if history
            else None
        )
        if (
            history
            and history_cut
            and cheapest_total <= history_cut
            and not _in_cooldown(session, product.id, "minimo_historico", settings.alert_cooldown_hours)
        ):
            pct = (history - cheapest_total) / history * Decimal("100")
            message = (
                f"[Mínimo histórico] {product.name}\n"
                f"Mais barato: {cheapest_store} por R$ {cheapest_total:.2f}\n"
                f"Mínimo anterior: R$ {history:.2f}\n"
                f"Queda: {pct:.1f}%"
            )
            created.append(
                _new_alert(
                    product.id,
                    "minimo_historico",
                    message,
                    {
                        "cheapest_store": cheapest_store,
                        "cheapest_total": str(cheapest_total),
                        "previous_min": str(history),
                    },
                )
            )

    for alert in created:
        session.add(alert)
    return created


def run_alert_check(session: Session, settings: Settings) -> int:
    """Avalia todos os itens monitorados, persiste e envia alertas pendentes."""
    total = 0
    watches = session.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
    for watch in watches:
        alerts = check_watch_item(session, watch, settings)
        session.flush()
        for alert in alerts:
            alert.sent = send_telegram(
                alert.message, settings.telegram_bot_token, settings.telegram_chat_id
            )
            alert.sent_at = datetime.now(timezone.utc) if alert.sent else None
        total += len(alerts)
    session.commit()
    return total
