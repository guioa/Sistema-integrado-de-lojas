import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st
from sqlalchemy import select

from app.alerts import latest_snapshots_by_store
from app.db import SessionLocal, init_db
from app.models import Alert, Coupon, Listing, PriceSnapshot, Product, WatchItem

st.set_page_config(page_title="Monitor de preços", page_icon="🛒", layout="wide")
init_db()
session = SessionLocal()

st.title("🛒 Monitor de preços")

tab_watch, tab_history, tab_alerts, tab_coupons = st.tabs(
    ["Watchlist", "Histórico", "Alertas", "Cupons"]
)

with tab_watch:
    watches = session.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
    if not watches:
        st.info('Nenhum produto monitorado. Use o CLI: sil add --query "..."')
    for watch in watches:
        product = watch.product
        st.subheader(f"#{product.id} {product.name}")
        latest = latest_snapshots_by_store(session, product.id)
        if not latest:
            st.caption("Sem ofertas coletadas ainda.")
            continue
        rows = [
            {
                "Loja": store,
                "Preço": float(snapshot.price),
                "Cupom": snapshot.coupon_code or "-",
                "Frete": (
                    float(snapshot.shipping_cost)
                    if snapshot.shipping_cost is not None
                    else None
                ),
                "Imposto": float(snapshot.tax_estimate),
                "Total": float(snapshot.total),
                "Coletado": snapshot.captured_at,
            }
            for store, snapshot in latest.items()
        ]
        st.dataframe(
            pd.DataFrame(rows).sort_values("Total"),
            hide_index=True,
            use_container_width=True,
        )

with tab_history:
    products = session.scalars(select(Product).order_by(Product.name)).all()
    if not products:
        st.info("Nenhum produto cadastrado.")
    else:
        choice = st.selectbox("Produto", products, format_func=lambda p: f"#{p.id} {p.name}")
        rows = session.execute(
            select(Listing.store, PriceSnapshot.captured_at, PriceSnapshot.total)
            .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
            .where(Listing.product_id == choice.id)
            .order_by(PriceSnapshot.captured_at)
        ).all()
        if rows:
            frame = pd.DataFrame(
                [
                    {"Data": captured_at, "Loja": store, "Total": float(total)}
                    for store, captured_at, total in rows
                ]
            )
            pivot = frame.pivot_table(
                index="Data", columns="Loja", values="Total", aggfunc="last"
            )
            st.line_chart(pivot)
        else:
            st.caption("Sem histórico para este produto.")

with tab_alerts:
    alerts = session.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(50)).all()
    if not alerts:
        st.info("Nenhum alerta gerado ainda.")
    for alert in alerts:
        sent = "enviado" if alert.sent else "não enviado"
        st.markdown(
            f"**{alert.rule}** · {alert.created_at:%d/%m/%Y %H:%M} · {sent}"
        )
        st.text(alert.message)
        st.divider()

with tab_coupons:
    coupons = session.scalars(select(Coupon).order_by(Coupon.store)).all()
    if coupons:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Loja": coupon.store,
                        "Código": coupon.code,
                        "Tipo": coupon.discount_type,
                        "Valor": float(coupon.discount_value),
                        "Mínimo": float(coupon.min_purchase or 0),
                        "Ativo": coupon.active,
                        "Válido até": coupon.valid_to,
                    }
                    for coupon in coupons
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("Nenhum cupom cadastrado.")

session.close()
