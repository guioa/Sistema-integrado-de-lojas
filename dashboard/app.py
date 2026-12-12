import asyncio
import concurrent.futures
import sys
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st
from sqlalchemy import func, select

from app.alerts import latest_snapshots_by_store, run_alert_check
from app.catalog import catalog_queries, discover_and_collect
from app.collection import collect_product, collect_watchlist
from app.config import get_settings
from app.coupons import add_coupon, expire_coupons
from app.db import SessionLocal, init_db
from app.models import Alert, Coupon, Listing, PriceSnapshot, Product, WatchItem

st.set_page_config(page_title="Monitor de Preços", page_icon="🛒", layout="wide")
init_db()
settings = get_settings()

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1250px;}
      h1 {letter-spacing: -0.03em;}
      div[data-testid="stMetric"] {
        background: #ffffff; border: 1px solid #e5e7eb; border-radius: 14px;
        padding: 14px 18px; box-shadow: 0 1px 2px rgba(16, 24, 40, 0.04);
      }
      div[data-testid="stMetricLabel"] p {font-size: 0.82rem; color: #6b7280;}
      div[data-testid="stExpander"] {border-radius: 12px;}
      .hero {
        background: linear-gradient(120deg, #16a34a 0%, #0ea5e9 100%);
        color: white; padding: 26px 30px; border-radius: 18px; margin-bottom: 18px;
      }
      .hero h1 {color: white; margin: 0; font-size: 2rem;}
      .hero p {margin: 6px 0 0; opacity: 0.92;}
      .badge {
        display: inline-block; padding: 2px 10px; border-radius: 999px;
        font-size: 0.78rem; font-weight: 600;
      }
      .badge-best {background: #dcfce7; color: #166534;}
      .badge-warn {background: #fef3c7; color: #92400e;}
    </style>
    """,
    unsafe_allow_html=True,
)


@contextmanager
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def run_async(coro):
    """Roda corrotina mesmo se já houver um event loop na thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def brl(value) -> str:
    if value is None:
        return "-"
    return f"R$ {Decimal(str(value)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _local_to_utc(day: date) -> datetime:
    naive = datetime.combine(day, time.max)
    return naive.astimezone().astimezone(timezone.utc)


st.markdown(
    """
    <div class="hero">
      <h1>🛒 Monitor de Preços</h1>
      <p>Compare o preço total entre as lojas e receba alertas quando a diferença valer a pena.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------- métricas
with db() as session:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    watches_count = session.scalar(
        select(func.count()).select_from(WatchItem).where(WatchItem.active.is_(True))
    )
    snapshots_24h = session.scalar(
        select(func.count()).select_from(PriceSnapshot).where(PriceSnapshot.captured_at >= since)
    )
    best_24h = session.scalar(
        select(func.min(PriceSnapshot.total)).where(PriceSnapshot.captured_at >= since)
    )
    alerts_sent = session.scalar(
        select(func.count()).select_from(Alert).where(Alert.sent.is_(True))
    )
    coupons_active = session.scalar(
        select(func.count()).select_from(Coupon).where(Coupon.active.is_(True))
    )

metric_cols = st.columns(5)
metric_cols[0].metric("Produtos monitorados", watches_count or 0)
metric_cols[1].metric("Ofertas (24h)", snapshots_24h or 0)
metric_cols[2].metric("Menor total (24h)", brl(best_24h))
metric_cols[3].metric("Alertas enviados", alerts_sent or 0)
metric_cols[4].metric("Cupons ativos", coupons_active or 0)

st.write("")

tab_products, tab_catalog, tab_history, tab_alerts, tab_coupons = st.tabs(
    ["🏷️ Produtos", "🔎 Catálogo", "📈 Histórico", "🔔 Alertas", "🎟️ Cupons"]
)

# ---------------------------------------------------------------- produtos
with tab_products:
    action_cols = st.columns([1.2, 1.2, 3])
    with db() as session:
        if action_cols[0].button("🔄 Atualizar preços agora", width="stretch"):
            with st.spinner("Coletando ofertas nas lojas..."):
                count = run_async(collect_watchlist(session, settings))
            st.success(f"{count} oferta(s) atualizada(s).")
            st.rerun()
        if action_cols[1].button("🔔 Verificar alertas", width="stretch"):
            expire_coupons(session)
            count = run_alert_check(session, settings)
            st.success(f"{count} alerta(s) gerado(s).")
            st.rerun()

    with st.expander("➕ Adicionar produto", expanded=False):
        with st.form("add_product", clear_on_submit=True):
            query = st.text_input(
                "Produto para buscar", placeholder="ex.: geladeira frost free 400l inox"
            )
            col_a, col_b, col_c = st.columns(3)
            brand = col_a.text_input("Marca (opcional)")
            target = col_b.text_input("Preço total alvo (R$, opcional)")
            cep = col_c.text_input("CEP para frete", value=settings.cep)
            submitted = st.form_submit_button("Adicionar e buscar preços", width="stretch")
        if submitted and query.strip():
            with db() as session:
                product = Product(name=query.strip(), brand=brand.strip() or None)
                session.add(product)
                session.flush()
                session.add(
                    WatchItem(
                        product_id=product.id,
                        target_total_price=Decimal(target) if target.strip() else None,
                        cep=cep.strip() or None,
                    )
                )
                session.commit()
                with st.spinner("Buscando ofertas nas lojas..."):
                    count = run_async(collect_product(session, product, settings))
            st.success(
                f"Produto adicionado e {count} loja(s) coletada(s). "
                'Use "Atualizar preços agora" para renovar.'
            )
        elif submitted:
            st.warning("Digite o nome do produto.")

    with db() as session:
        watches = session.scalars(
            select(WatchItem).where(WatchItem.active.is_(True)).order_by(WatchItem.id)
        ).all()
        if not watches:
            st.info('Nenhum produto monitorado ainda. Use "Adicionar produto" acima.')
        for watch in watches:
            product = watch.product
            latest = latest_snapshots_by_store(session, product.id)
            with st.container(border=True):
                head_cols = st.columns([3, 1.4, 1, 1])
                head_cols[0].markdown(f"#### {product.name}")
                head_cols[1].caption(
                    f"Alvo: {brl(watch.target_total_price)}"
                    if watch.target_total_price
                    else "Sem preço alvo"
                )
                if head_cols[2].button("Coletar", key=f"collect_{watch.id}"):
                    with st.spinner("Coletando..."):
                        count = run_async(collect_product(session, product, settings))
                    st.success(f"{count} loja(s) coletada(s).")
                    st.rerun()
                if head_cols[3].button("Desativar", key=f"stop_{watch.id}"):
                    watch.active = False
                    session.commit()
                    st.rerun()

                if not latest:
                    st.caption("Sem ofertas coletadas ainda.")
                    continue

                cheapest_store = min(latest, key=lambda store: latest[store].total)
                st.markdown(
                    f'<span class="badge badge-best">melhor: {cheapest_store} · '
                    f"{brl(latest[cheapest_store].total)}</span>",
                    unsafe_allow_html=True,
                )
                rows = []
                for store, snapshot in sorted(
                    latest.items(), key=lambda item: item[1].total
                ):
                    if snapshot.coupon_code:
                        coupon = snapshot.coupon_code
                    else:
                        coupon = "-"
                    rows.append(
                        {
                            "Loja": store,
                            "Preço": float(snapshot.price),
                            "Cupom": coupon,
                            "Frete": (
                                float(snapshot.shipping_cost)
                                if snapshot.shipping_cost is not None
                                else None
                            ),
                            "Imposto": float(snapshot.tax_estimate),
                            "Total": float(snapshot.total),
                            "Oferta": (
                                snapshot.listing.url
                                if snapshot.listing and snapshot.listing.url
                                else None
                            ),
                        }
                    )
                st.dataframe(
                    pd.DataFrame(rows),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Preço": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Frete": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Imposto": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Total": st.column_config.NumberColumn(format="R$ %.2f"),
                        "Oferta": st.column_config.LinkColumn(display_text="abrir"),
                    },
                )

# ---------------------------------------------------------------- catálogo
with tab_catalog:
    st.subheader("Descobrir produtos")
    st.caption(
        "Sugestões populares de tecnologia e eletrodomésticos. "
        "Selecione e o sistema busca preços nas lojas e adiciona à watchlist."
    )
    options = catalog_queries()
    selected = st.multiselect("Sugestões", options, default=options[:3])
    run_cols = st.columns([1.2, 1.2, 3])
    if run_cols[0].button("🔎 Buscar selecionados", width="stretch"):
        if not selected:
            st.warning("Selecione ao menos uma sugestão.")
        else:
            with db() as session:
                with st.spinner(f"Buscando {len(selected)} produto(s) nas lojas..."):
                    added, collected = run_async(
                        discover_and_collect(session, settings, selected)
                    )
            st.success(
                f"{added} produto(s) novo(s) e {collected} oferta(s) coletada(s). "
                "Veja na aba Produtos."
            )
            st.rerun()
    if run_cols[1].button(
        "⚡ Atualizar tudo",
        width="stretch",
        help="Coleta os produtos monitorados, expira cupons vencidos e verifica alertas.",
    ):
        with db() as session:
            with st.spinner("Atualizando preços, cupons e alertas..."):
                offers = run_async(collect_watchlist(session, settings))
                expired = expire_coupons(session)
                alerts = run_alert_check(session, settings)
        st.success(
            f"{offers} oferta(s) atualizada(s), {expired} cupom(ns) expirado(s) "
            f"e {alerts} alerta(s) gerado(s)."
        )
        st.rerun()
    st.divider()
    st.markdown(
        "**Cupons:** cadastre os códigos reais na aba 🎟️ Cupons. "
        "A descoberta automática de cupons depende de fontes oficiais de cada loja."
    )

# ---------------------------------------------------------------- histórico
with tab_history:
    with db() as session:
        products = session.scalars(select(Product).order_by(Product.name)).all()
        if not products:
            st.info("Cadastre um produto para ver o histórico.")
            products = []
        else:
            choice = st.selectbox(
                "Produto", products, format_func=lambda product: f"#{product.id} {product.name}"
            )
            stores = [
                row
                for row in session.scalars(
                    select(Listing.store)
                    .where(Listing.product_id == choice.id)
                    .distinct()
                ).all()
            ]
            filters = st.columns([2, 1])
            selected_stores = filters[0].multiselect("Lojas", stores, default=stores)
            period = filters[1].selectbox(
                "Período", ["7 dias", "30 dias", "90 dias", "Tudo"], index=1
            )
            query = (
                select(Listing.store, PriceSnapshot.captured_at, PriceSnapshot.total)
                .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
                .where(Listing.product_id == choice.id)
                .order_by(PriceSnapshot.captured_at)
            )
            if period != "Tudo":
                days = int(period.split()[0])
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                query = query.where(PriceSnapshot.captured_at >= cutoff)
            rows = session.execute(query).all()
        if products and rows:
            frame = pd.DataFrame(
                [
                    {"Data": captured, "Loja": store, "Total": float(total)}
                    for store, captured, total in rows
                    if store in selected_stores
                ]
            )
            if frame.empty:
                st.caption("Sem dados para as lojas selecionadas.")
            else:
                pivot = frame.pivot_table(
                    index="Data", columns="Loja", values="Total", aggfunc="last"
                )
                st.line_chart(pivot, height=340)
                with st.expander("Ver dados brutos"):
                    st.dataframe(frame, hide_index=True, width="stretch")
        elif products:
            st.caption("Sem histórico para os filtros escolhidos.")

# ---------------------------------------------------------------- alertas
with tab_alerts:
    with db() as session:
        rule_filter = st.selectbox(
            "Regra", ["todas", "discrepancia", "minimo_historico"], index=0
        )
        query = select(Alert).order_by(Alert.created_at.desc()).limit(100)
        if rule_filter != "todas":
            query = (
                select(Alert)
                .where(Alert.rule == rule_filter)
                .order_by(Alert.created_at.desc())
                .limit(100)
            )
        alerts = session.scalars(query).all()
        if not alerts:
            st.info("Nenhum alerta gerado ainda.")
        for alert in alerts:
            status = "✅ enviado" if alert.sent else "⏳ pendente"
            product_name = alert.product.name if alert.product else f"produto #{alert.product_id}"
            with st.expander(
                f"{'🚨' if alert.rule == 'discrepancia' else '📉'} "
                f"{product_name} · {alert.created_at:%d/%m %H:%M} · {status}"
            ):
                st.text(alert.message)

# ---------------------------------------------------------------- cupons
with tab_coupons:
    left, right = st.columns([1.4, 1])
    with left:
        st.subheader("Cupons cadastrados")
        if st.button("🧹 Expirar cupons vencidos"):
            with db() as session:
                expired = expire_coupons(session)
            st.success(f"{expired} cupom(ns) expirado(s).")
        with db() as session:
            coupons = session.scalars(select(Coupon).order_by(Coupon.store, Coupon.code)).all()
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
                                "Validade": coupon.valid_to,
                                "Ativo": coupon.active,
                            }
                            for coupon in coupons
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                )
                active = [coupon for coupon in coupons if coupon.active]
                if active:
                    chosen = st.selectbox(
                        "Desativar cupom",
                        active,
                        format_func=lambda coupon: f"{coupon.store} · {coupon.code}",
                    )
                    if st.button("Desativar cupom selecionado"):
                        chosen.active = False
                        session.commit()
                        st.rerun()
            else:
                st.caption("Nenhum cupom cadastrado.")
    with right:
        st.subheader("Novo cupom")
        with st.form("add_coupon", clear_on_submit=True):
            store = st.text_input("Loja", placeholder="ex.: carrefour")
            code = st.text_input("Código", placeholder="ex.: CUPOM10")
            kind = st.selectbox("Tipo", ["percent", "fixed", "shipping"])
            col_a, col_b = st.columns(2)
            value = col_a.number_input("Valor", min_value=0.0, step=1.0)
            minimum = col_b.number_input("Compra mínima", min_value=0.0, step=1.0)
            valid_to = st.date_input("Válido até (opcional)", value=None)
            if st.form_submit_button("Salvar cupom", width="stretch"):
                if store.strip() and code.strip() and value > 0:
                    with db() as session:
                        add_coupon(
                            session,
                            store=store.strip(),
                            code=code.strip().upper(),
                            discount_type=kind,
                            discount_value=Decimal(str(value)),
                            min_purchase=Decimal(str(minimum)),
                            valid_to=_local_to_utc(valid_to) if valid_to else None,
                        )
                    st.success("Cupom salvo.")
                else:
                    st.warning("Preencha loja, código e valor.")
