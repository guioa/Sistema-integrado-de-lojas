from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import re

CENT = Decimal("0.01")


def money(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def parse_brl(text: str | None) -> Decimal | None:
    """Converte texto de preço brasileiro ('R$ 1.234,56') em Decimal."""
    if not text:
        return None
    match = re.search(r"(\d[\d\.]*,\d{2})", text)
    if match:
        return money(match.group(1).replace(".", "").replace(",", "."))
    match = re.search(r"(\d[\d\.]*)", text)
    if match:
        return money(match.group(1).replace(".", ""))
    return None


@dataclass(frozen=True)
class CouponRule:
    discount_type: str  # percent | fixed | shipping
    discount_value: Decimal
    min_purchase: Decimal = Decimal("0")


@dataclass(frozen=True)
class PriceBreakdown:
    price: Decimal
    coupon_discount: Decimal
    shipping_cost: Decimal
    tax_estimate: Decimal
    total: Decimal


def coupon_effects(
    price: Decimal, shipping: Decimal, coupon: CouponRule | None
) -> tuple[Decimal, Decimal]:
    """Retorna (desconto no preço, desconto no frete)."""
    if coupon is None or price < coupon.min_purchase:
        return Decimal("0"), Decimal("0")
    if coupon.discount_type == "percent":
        return money(price * coupon.discount_value / Decimal("100")), Decimal("0")
    if coupon.discount_type == "fixed":
        return min(money(coupon.discount_value), price), Decimal("0")
    if coupon.discount_type == "shipping":
        return Decimal("0"), min(money(coupon.discount_value), shipping)
    return Decimal("0"), Decimal("0")


def estimate_tax(
    store: str,
    price: Decimal,
    imported_stores: set[str],
    import_tax_pct: float,
    icms_pct: float,
) -> Decimal:
    """Estimativa de imposto apenas para lojas de importados.

    Preços de lojas nacionais já incluem tributos. Para importados
    (ex.: AliExpress, Shopee) aplicamos uma alíquota estimada configurável
    (imposto de importação + ICMS), pois o valor final depende do regime
    aduaneiro vigente e do valor da compra.
    """
    if store.lower() not in {item.lower() for item in imported_stores}:
        return Decimal("0")
    rate = (Decimal(str(import_tax_pct)) + Decimal(str(icms_pct))) / Decimal("100")
    return money(price * rate)


def build_breakdown(
    price: Decimal, shipping: Decimal, coupon: CouponRule | None, tax: Decimal
) -> PriceBreakdown:
    price = money(price)
    shipping = money(shipping)
    price_discount, shipping_discount = coupon_effects(price, shipping, coupon)
    total = max(Decimal("0"), price - price_discount)
    total += max(Decimal("0"), shipping - shipping_discount)
    total += tax
    return PriceBreakdown(
        price=price,
        coupon_discount=money(price_discount + shipping_discount),
        shipping_cost=shipping,
        tax_estimate=tax,
        total=money(total),
    )
