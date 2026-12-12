from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.display import format_brl, pretty_title, store_label
from app.models import Alert, Listing, PriceSnapshot, WatchItem
from app.notifier import send_telegram


def _store_lines(totals: dict[str, Decimal], cheapest_store: str) -> list[str]:
    return [
        f"🏪 {store_label(store)}: {format_brl(total)}"
        for store, total in sorted(totals.items(), key=lambda item: item[1])
        if store != cheapest_store
    ][:3]


def _build_message(
    *,
    emoji: str,
    title: str,
    product_name: str,
    cheapest_store: str,
    cheapest_total: Decimal,
    details: list[str],
    link: str | None,
    note: str,
) -> str:
    lines = [
        f"{emoji} <b>{title}</b>",
        f"📦 {pretty_title(product_name)}",
        f"🏆 <b>{store_label(cheapest_store)}</b> por <b>{format_brl(cheapest_total)}</b>",
        *details,
    ]
    if link:
        lines.append(f'🔗 <a href="{escape(link, quote=True)}">Ver oferta</a>')
    if note:
        lines.append(f"⚠️ {note}")
    return "\n".join(lines)


def latest_snapshots_by_store(session: Session, product_id: int) -> dict[str, PriceSnapshot]:
    """Último snapshot disponível de cada loja para o produto.

    Prefere o snapshot mais recente com frete conhecido; se a loja nunca cotou
    frete, usa o mais recente mesmo assim (frete aparece como não cotado).
    """
    rows = session.execute(
        select(Listing.store, PriceSnapshot)
        .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
        .where(Listing.product_id == product_id, PriceSnapshot.available.is_(True))
        .order_by(PriceSnapshot.captured_at.desc())
    ).all()
    latest: dict[str, PriceSnapshot] = {}
    for store, snapshot in rows:
        current = latest.get(store)
        if current is None:
            latest[store] = snapshot
        elif current.shipping_cost is None and snapshot.shipping_cost is not None:
            latest[store] = snapshot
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
    unknown_shipping = sorted(
        store for store, snapshot in latest.items() if snapshot.shipping_cost is None
    )
    note = (
        f"Frete não cotado em {', '.join(store_label(store) for store in unknown_shipping)}"
        if unknown_shipping
        else ""
    )

    if len(totals) >= 2:
        median_total = median(totals.values())
        cheapest_store, cheapest_total = min(totals.items(), key=lambda item: item[1])
        cheapest_snapshot = latest[cheapest_store]
        link = cheapest_snapshot.listing.url if cheapest_snapshot.listing else None

        discrepancy_cut = median_total * (Decimal("1") - Decimal(str(settings.discrepancy_pct)) / Decimal("100"))
        if (
            median_total > 0
            and cheapest_total <= discrepancy_cut
            and not _in_cooldown(session, product.id, "discrepancia", settings.alert_cooldown_hours)
        ):
            savings = median_total - cheapest_total
            pct = savings / median_total * Decimal("100")
            pct_text = f"{pct:.1f}".replace(".", ",")
            message = _build_message(
                emoji="🚨",
                title="Discrepância de preço",
                product_name=product.name,
                cheapest_store=cheapest_store,
                cheapest_total=cheapest_total,
                details=[
                    f"📊 Mediana das lojas: {format_brl(median_total)}",
                    f"💸 Economia: {format_brl(savings)} ({pct_text}% abaixo)",
                    *_store_lines(totals, cheapest_store),
                ],
                link=link,
                note=note,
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
                        "url": link,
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
            pct_text = f"{pct:.1f}".replace(".", ",")
            message = _build_message(
                emoji="📉",
                title="Mínimo histórico",
                product_name=product.name,
                cheapest_store=cheapest_store,
                cheapest_total=cheapest_total,
                details=[
                    f"📉 Mínimo anterior: {format_brl(history)}",
                    f"🔻 Queda: {pct_text}%",
                    *_store_lines(totals, cheapest_store),
                ],
                link=link,
                note=note,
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
                        "url": link,
                    },
                )
            )

    for alert in created:
        session.add(alert)
    return created


def _send_pending_alerts(session: Session, settings: Settings) -> int:
    """Reenvia alertas pendentes (falhas transitórias do Telegram são retentadas)."""
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return 0
    since = datetime.now(timezone.utc) - timedelta(days=7)
    pending = session.scalars(
        select(Alert)
        .where(Alert.sent.is_(False), Alert.created_at >= since)
        .order_by(Alert.created_at)
        .limit(50)
    ).all()
    sent = 0
    for alert in pending:
        if send_telegram(
            alert.message,
            settings.telegram_bot_token,
            settings.telegram_chat_id,
            parse_mode="HTML",
        ):
            alert.sent = True
            alert.sent_at = datetime.now(timezone.utc)
            sent += 1
    session.commit()
    return sent


def run_alert_check(session: Session, settings: Settings) -> int:
    """Avalia todos os itens monitorados, persiste e envia alertas pendentes."""
    total = 0
    watches = session.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
    for watch in watches:
        total += len(check_watch_item(session, watch, settings))
    # Commit antes do HTTP: não segura o lock de escrita durante o envio.
    session.commit()
    _send_pending_alerts(session, settings)
    return total
