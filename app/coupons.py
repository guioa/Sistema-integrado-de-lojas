from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Coupon
from app.pricing import CouponRule, money


def _aware(value: datetime) -> datetime:
    """SQLite devolve datetimes sem timezone; tratamos como UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _is_active(coupon: Coupon, now: datetime) -> bool:
    if not coupon.active:
        return False
    if coupon.valid_from and _aware(coupon.valid_from) > now:
        return False
    if coupon.valid_to and _aware(coupon.valid_to) < now:
        return False
    return True


def coupon_estimated_value(coupon: Coupon, price: Decimal, shipping: Decimal) -> Decimal:
    if price < (coupon.min_purchase or Decimal("0")):
        return Decimal("0")
    if coupon.discount_type == "percent":
        return money(price * coupon.discount_value / Decimal("100"))
    if coupon.discount_type == "fixed":
        return min(money(coupon.discount_value), price)
    if coupon.discount_type == "shipping" and shipping > 0:
        return min(money(coupon.discount_value), shipping)
    return Decimal("0")


def best_coupon(
    session: Session,
    store: str,
    price: Decimal,
    shipping: Decimal = Decimal("0"),
    now: datetime | None = None,
) -> Coupon | None:
    """Melhor cupom ativo para a loja/preço, pelo desconto estimado."""
    now = now or datetime.now(timezone.utc)
    best: Coupon | None = None
    best_value = Decimal("0")
    coupons = session.scalars(
        select(Coupon).where(Coupon.store == store.lower(), Coupon.active.is_(True))
    ).all()
    for coupon in coupons:
        if not _is_active(coupon, now):
            continue
        value = coupon_estimated_value(coupon, price, shipping)
        if value > best_value:
            best, best_value = coupon, value
    return best


def to_rule(coupon: Coupon | None) -> CouponRule | None:
    if coupon is None:
        return None
    return CouponRule(
        discount_type=coupon.discount_type,
        discount_value=coupon.discount_value,
        min_purchase=coupon.min_purchase or Decimal("0"),
    )


def add_coupon(
    session: Session,
    store: str,
    code: str,
    discount_type: str,
    discount_value: Decimal,
    description: str | None = None,
    min_purchase: Decimal = Decimal("0"),
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
    source: str = "manual",
) -> Coupon:
    coupon = session.scalar(
        select(Coupon).where(Coupon.store == store.lower(), Coupon.code == code)
    )
    if coupon is None:
        coupon = Coupon(store=store.lower(), code=code)
        session.add(coupon)
    coupon.discount_type = discount_type
    coupon.discount_value = money(discount_value)
    coupon.description = description
    coupon.min_purchase = money(min_purchase)
    coupon.valid_from = valid_from
    coupon.valid_to = valid_to
    coupon.source = source
    coupon.active = True
    session.commit()
    return coupon


def expire_coupons(session: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    expired = 0
    for coupon in session.scalars(select(Coupon).where(Coupon.active.is_(True))).all():
        if coupon.valid_to and _aware(coupon.valid_to) < now:
            coupon.active = False
            expired += 1
    session.commit()
    return expired
