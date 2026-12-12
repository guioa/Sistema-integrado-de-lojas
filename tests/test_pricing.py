from decimal import Decimal

from app.pricing import CouponRule, build_breakdown, coupon_effects, estimate_tax, parse_brl


def test_parse_brl():
    assert parse_brl("R$ 2.146,90") == Decimal("2146.90")
    assert parse_brl("R$\xa01.234,56") == Decimal("1234.56")
    assert parse_brl("1234") == Decimal("1234.00")
    assert parse_brl("sem preco") is None
    assert parse_brl(None) is None


def test_coupon_percent():
    discount, shipping_discount = coupon_effects(
        Decimal("1000"), Decimal("50"), CouponRule("percent", Decimal("10"))
    )
    assert discount == Decimal("100.00")
    assert shipping_discount == Decimal("0")


def test_coupon_fixed_respects_min_purchase():
    coupon = CouponRule("fixed", Decimal("100"), min_purchase=Decimal("500"))
    assert coupon_effects(Decimal("400"), Decimal("0"), coupon) == (Decimal("0"), Decimal("0"))
    assert coupon_effects(Decimal("600"), Decimal("0"), coupon)[0] == Decimal("100.00")


def test_coupon_shipping():
    discount, shipping_discount = coupon_effects(
        Decimal("200"), Decimal("30"), CouponRule("shipping", Decimal("999"))
    )
    assert discount == Decimal("0")
    assert shipping_discount == Decimal("30.00")


def test_coupon_none():
    assert coupon_effects(Decimal("100"), Decimal("10"), None) == (Decimal("0"), Decimal("0"))


def test_estimate_tax_national_vs_imported():
    assert estimate_tax("mercadolivre", Decimal("1000"), {"aliexpress"}, 60, 17) == Decimal("0")
    assert estimate_tax("aliexpress", Decimal("1000"), {"aliexpress"}, 60, 17) == Decimal("770.00")


def test_build_breakdown():
    breakdown = build_breakdown(
        Decimal("1000"), Decimal("50"), CouponRule("percent", Decimal("10")), Decimal("0")
    )
    assert breakdown.price == Decimal("1000.00")
    assert breakdown.coupon_discount == Decimal("100.00")
    assert breakdown.shipping_cost == Decimal("50.00")
    assert breakdown.total == Decimal("950.00")


def test_build_breakdown_with_tax():
    breakdown = build_breakdown(Decimal("100"), Decimal("0"), None, Decimal("77.00"))
    assert breakdown.total == Decimal("177.00")
