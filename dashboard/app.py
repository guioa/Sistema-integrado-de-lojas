import asyncio
import concurrent.futures
import re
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
from app.catalog import catalog_queries, discover_and_collect, next_uncatalogued
from app.collection import collect_product, collect_watchlist
from app.config import get_settings
from app.coupons import add_coupon, expire_coupons
from app.db import SessionLocal, init_db
from app.display import format_brl, pretty_title, store_label
from app.matching import canonical_gtin
from app.models import Alert, Coupon, Listing, PriceSnapshot, Product, WatchItem
from app.search import search_all

st.set_page_config(page_title="Monitor de Preços", page_icon="🛒", layout="wide")
init_db()
settings = get_settings()

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1280px;}
      .hero {
        background: linear-gradient(120deg, #f43f5e 0%, #7c3aed 52%, #38bdf8 100%);
        color: #fff; padding: 28px 32px; border-radius: 20px; margin-bottom: 20px;
        box-shadow: 0 12px 40px rgba(124, 58, 237, .35);
      }
      .hero h1 {color: #fff; margin: 0; font-size: 2rem; letter-spacing: -0.03em;}
      .hero p {margin: 6px 0 0; opacity: .92;}
      div[data-testid="stMetric"] {
        background: #151d2e; border: 1px solid #263149; border-radius: 16px;
        padding: 14px 18px; box-shadow: 0 10px 30px rgba(0, 0, 0, .25);
      }
      div[data-testid="stMetricLabel"] p {color: #94a3b8; font-size: .8rem;}
      div[data-testid="stMetricValue"] {color: #f8fafc;}
      div[data-testid="stExpander"] details {
        background: #111827; border: 1px solid #263149; border-radius: 14px;
      }
      .stTabs [data-baseweb="tab-list"] {
        gap: 6px; background: #0f172a; padding: 6px; border-radius: 12px;
      }
      .stTabs [data-baseweb="tab"] {border-radius: 9px; padding: 8px 14px; color: #94a3b8;}
      .stTabs [aria-selected="true"] {background: #1e293b; color: #f8fafc;}
      .badge {
        display: inline-block; padding: 3px 10px; border-radius: 999px;
        font-size: .78rem; font-weight: 600;
      }
      .badge-best {background: rgba(34, 197, 94, .15); color: #4ade80;}
      .badge-warn {background: rgba(245, 158, 11, .15); color: #fbbf24;}
      .offer-row {
        display: flex; align-items: center; gap: 14px;
        background: #111827; border: 1px solid #263149; border-radius: 14px;
        padding: 10px 14px; margin-bottom: 8px;
      }
      .offer-row.best {border-color: rgba(74, 222, 128, .55);}
      .offer-img {
        width: 54px; height: 54px; object-fit: contain; border-radius: 10px;
        background: #fff; padding: 4px; flex-shrink: 0;
      }
      .offer-ph {background: #1e293b;}
      .offer-main {flex: 1; min-width: 0;}
      .offer-store {font-weight: 700; color: #f8fafc;}
      .offer-meta {font-size: .78rem; color: #94a3b8;}
      .offer-total {font-size: 1.12rem; font-weight: 800; color: #4ade80; white-space: nowrap;}
      .offer-link {color: #38bdf8; text-decoration: none; font-weight: 600; white-space: nowrap;}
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


def _run_in_thread(work):
    """Executa trabalho com sessão própria em outra thread (sem cruzar sessões)."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(work).result()


def _collect(product_id: int | None = None) -> int:
    def work() -> int:
        session = SessionLocal()
        try:
            if product_id is None:
                return asyncio.run(collect_watchlist(session, settings))
            product = session.get(Product, product_id)
            if product is None:
                return 0
            return asyncio.run(collect_product(session, product, settings))
        finally:
            session.close()

    return _run_in_thread(work)


def _check_alerts() -> int:
    def work() -> int:
        session = SessionLocal()
        try:
            expire_coupons(session)
            return run_alert_check(session, settings)
        finally:
            session.close()

    return _run_in_thread(work)


def _discover(queries: list[str]) -> tuple[int, int]:
    def work() -> tuple[int, int]:
        session = SessionLocal()
        try:
            return asyncio.run(discover_and_collect(session, settings, queries))
        finally:
            session.close()

    return _run_in_thread(work)


def _search_all(query: str) -> list[dict]:
    def work() -> list[dict]:
        session = SessionLocal()
        try:
            rows = asyncio.run(search_all(session, settings, query))
        finally:
            session.close()
        return [
            {
                "Foto": row.image,
                "Loja": store_label(row.store),
                "Produto": pretty_title(row.title),
                "Preço": row.price,
                "EAN": row.ean,
                "Disponível": row.available,
                "Similaridade": row.similarity,
                "Link": row.url,
            }
            for row in rows
        ]

    return _run_in_thread(work)


def _monitor_offers(rows: list[dict]) -> int:
    def work() -> int:
        session = SessionLocal()
        try:
            added = 0
            for row in rows:
                ean = canonical_gtin(row["EAN"]) if row.get("EAN") else None
                if ean and session.scalar(select(Product).where(Product.ean == ean)):
                    continue
                product = Product(name=row["Produto"], ean=ean)
                session.add(product)
                session.flush()
                session.add(WatchItem(product_id=product.id, cep=settings.cep))
                session.commit()
                asyncio.run(collect_product(session, product, settings))
                added += 1
            return added
        finally:
            session.close()

    return _run_in_thread(work)


def brl(value) -> str:
    return format_brl(value)


def offer_rows_html(rows: list[dict]) -> str:
    from html import escape

    blocks = []
    for position, row in enumerate(rows):
        image = row.get("image") or ""
        img = (
            f'<img class="offer-img" src="{escape(image)}" />'
            if image
            else '<div class="offer-img offer-ph"></div>'
        )
        coupon = (
            f"🎟️ {escape(row['coupon'])} · "
            if row.get("coupon") not in (None, "-")
            else ""
        )
        freight = (
            f"frete {format_brl(row['freight'])} · "
            if row.get("freight") is not None
            else "frete n/d · "
        )
        tax = f"imposto {format_brl(row['tax'])} · " if row.get("tax") else ""
        best_class = " best" if position == 0 else ""
        blocks.append(
            f'<div class="offer-row{best_class}">'
            f"{img}"
            f'<div class="offer-main">'
            f'<div class="offer-store">{escape(store_label(row["store"]))}</div>'
            f'<div class="offer-meta">{coupon}{freight}{tax}'
            f"preço {format_brl(row['price'])}</div>"
            f"</div>"
            f'<div class="offer-total">{format_brl(row["total"])}</div>'
            f'<a class="offer-link" href="{escape(row["url"] or "#")}" target="_blank">abrir</a>'
            f"</div>"
        )
    return "".join(blocks)


def _local_to_utc(day: date) -> datetime:
    naive = datetime.combine(day, time.max)
    return naive.astimezone().astimezone(timezone.utc)


def flash(message: str) -> None:
    st.session_state["_flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("_flash", None)
    if message:
        st.success(message)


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

tab_products, tab_search, tab_catalog, tab_history, tab_alerts, tab_coupons = st.tabs(
    [
        "🏷️ Produtos",
        "🔍 Busca",
        "🔎 Catálogo",
        "📈 Histórico",
        "🔔 Alertas",
        "🎟️ Cupons",
    ]
)

# ---------------------------------------------------------------- produtos
with tab_products:
    show_flash()
    action_cols = st.columns([1.2, 1.2, 1.4, 2])
    if action_cols[0].button("🔄 Atualizar preços agora", width="stretch"):
        with st.spinner("Coletando ofertas nas lojas..."):
            count = _collect()
        flash(f"{count} oferta(s) atualizada(s).")
        st.rerun()
    if action_cols[1].button("🔔 Verificar alertas", width="stretch"):
        with st.spinner("Avaliando regras e enviando alertas..."):
            count = _check_alerts()
        flash(f"{count} alerta(s) gerado(s).")
        st.rerun()
    if action_cols[2].button(
        "🔎 Pesquisar mais produtos",
        width="stretch",
        help="Adiciona os próximos itens do catálogo que ainda não estão monitorados.",
    ):
        with db() as session:
            pending = next_uncatalogued(session, 3)
        if not pending:
            flash("Todas as sugestões do catálogo já estão monitoradas.")
        else:
            with st.spinner(f"Pesquisando {len(pending)} produto(s) novo(s)..."):
                added, collected = _discover(pending)
            flash(f"{added} produto(s) novo(s) e {collected} oferta(s) coletada(s).")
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
                product_id = product.id
            with st.spinner("Buscando ofertas nas lojas..."):
                count = _collect(product_id)
            flash(f"Produto adicionado e {count} loja(s) coletada(s).")
            st.rerun()
        elif submitted:
            st.warning("Digite o nome do produto.")

    cards = []
    with db() as session:
        watches = session.scalars(
            select(WatchItem).where(WatchItem.active.is_(True)).order_by(WatchItem.id)
        ).all()
        for watch in watches:
            product = watch.product
            latest = latest_snapshots_by_store(session, product.id)
            rows = [
                {
                    "store": store,
                    "price": float(snapshot.price),
                    "coupon": snapshot.coupon_code or "-",
                    "freight": (
                        float(snapshot.shipping_cost)
                        if snapshot.shipping_cost is not None
                        else None
                    ),
                    "tax": float(snapshot.tax_estimate),
                    "total": float(snapshot.total),
                    "url": (
                        snapshot.listing.url if snapshot.listing and snapshot.listing.url else None
                    ),
                    "image": (
                        snapshot.listing.image_url
                        if snapshot.listing and snapshot.listing.image_url
                        else ""
                    ),
                }
                for store, snapshot in sorted(latest.items(), key=lambda item: item[1].total)
            ]
            cards.append(
                {
                    "watch_id": watch.id,
                    "product_id": product.id,
                    "name": product.name,
                    "target": watch.target_total_price,
                    "rows": rows,
                }
            )

    if not cards:
        st.info('Nenhum produto monitorado ainda. Use "Adicionar produto" acima.')
    for card in cards:
        with st.container(border=True):
            head_cols = st.columns([3, 1.4, 1, 1])
            head_cols[0].markdown(f"#### {pretty_title(card['name'])}")
            head_cols[1].caption(
                f"Alvo: {brl(card['target'])}" if card["target"] else "Sem preço alvo"
            )
            if head_cols[2].button("Coletar", key=f"collect_{card['watch_id']}"):
                with st.spinner("Coletando..."):
                    count = _collect(card["product_id"])
                flash(f"{count} loja(s) coletada(s).")
                st.rerun()
            if head_cols[3].button("Desativar", key=f"stop_{card['watch_id']}"):
                with db() as session:
                    watch = session.get(WatchItem, card["watch_id"])
                    if watch:
                        watch.active = False
                        session.commit()
                flash("Monitoramento desativado.")
                st.rerun()

            if not card["rows"]:
                st.caption("Sem ofertas coletadas ainda.")
                continue
            best = card["rows"][0]
            st.markdown(
                f'<span class="badge badge-best">melhor: {store_label(best["store"])} · '
                f"{brl(best['total'])}</span>",
                unsafe_allow_html=True,
            )
            st.markdown(offer_rows_html(card["rows"]), unsafe_allow_html=True)

# ---------------------------------------------------------------- busca
with tab_search:
    st.subheader("Buscar nas lojas")
    st.caption(
        "Busca ao vivo em todas as lojas configuradas e filtra antes de monitorar."
    )
    search_cols = st.columns([3, 1])
    query = search_cols[0].text_input(
        "O que você procura?",
        placeholder="ex.: air fryer 5 litros",
        label_visibility="collapsed",
    )
    if search_cols[1].button("🔎 Buscar", width="stretch"):
        if not query.strip():
            st.warning("Digite o que quer buscar.")
        else:
            with st.spinner("Consultando as lojas (pode levar ~20s)..."):
                st.session_state["search_rows"] = _search_all(query.strip())
                st.session_state["search_query"] = query.strip()

    search_rows = st.session_state.get("search_rows", [])
    searched = "search_rows" in st.session_state
    if searched and not search_rows:
        st.info("Nenhuma oferta encontrada nas lojas.")
    if search_rows:
        frame = pd.DataFrame(search_rows)
        filter_cols = st.columns([1.3, 1.3, 1])
        stores = sorted(frame["Loja"].unique())
        chosen_stores = filter_cols[0].multiselect("Lojas", stores, default=stores)
        price_min = float(frame["Preço"].min())
        price_max = float(frame["Preço"].max())
        if price_min == price_max:
            price_range = (price_min, price_max)
            filter_cols[1].caption(f"Faixa de preço: {brl(price_min)}")
        else:
            price_range = filter_cols[1].slider(
                "Faixa de preço",
                min_value=price_min,
                max_value=price_max,
                value=(price_min, price_max),
            )
        sort_label = filter_cols[2].selectbox(
            "Ordenar por", ["Menor preço", "Maior similaridade", "Loja"]
        )
        attention_cols = st.columns([2, 2, 1])
        exclude_terms = attention_cols[0].text_input(
            "Excluir termos do título",
            placeholder="capa, película, suporte",
            help="Separe por vírgula para tirar acessórios dos resultados.",
        )
        min_similarity = attention_cols[1].slider(
            "Similaridade mínima com a busca", 0, 100, 60
        )
        only_available = attention_cols[2].checkbox("Só disponíveis", value=True)

        filtered = frame[
            frame["Loja"].isin(chosen_stores)
            & frame["Preço"].between(*price_range)
            & (frame["Similaridade"] >= min_similarity)
        ]
        if only_available:
            filtered = filtered[filtered["Disponível"]]
        if exclude_terms.strip():
            terms = [term.strip().lower() for term in exclude_terms.split(",") if term.strip()]
            pattern = "|".join(re.escape(term) for term in terms)
            filtered = filtered[~filtered["Produto"].str.lower().str.contains(pattern, regex=True)]
        if sort_label == "Menor preço":
            filtered = filtered.sort_values("Preço")
        elif sort_label == "Maior similaridade":
            filtered = filtered.sort_values("Similaridade", ascending=False)
        else:
            filtered = filtered.sort_values(["Loja", "Preço"])

        st.caption(f"{len(filtered)} oferta(s) após os filtros")
        event = st.dataframe(
            filtered,
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="multi-row",
            column_config={
                "Foto": st.column_config.ImageColumn("Foto", width="small"),
                "Preço": st.column_config.NumberColumn(format="R$ %.2f"),
                "Similaridade": st.column_config.ProgressColumn(
                    min_value=0, max_value=100, format="%.0f"
                ),
                "Link": st.column_config.LinkColumn(display_text="abrir"),
            },
            key="search_table",
        )
        selected = [filtered.iloc[position] for position in event.selection.rows]
        if st.button(
            f"➕ Monitorar {len(selected)} selecionado(s)", disabled=not selected
        ):
            with st.spinner("Criando os monitoramentos e coletando preços..."):
                added = _monitor_offers([row.to_dict() for row in selected])
            flash(f"{added} produto(s) adicionado(s) à watchlist.")
            st.rerun()

# ---------------------------------------------------------------- catálogo
with tab_catalog:
    show_flash()
    st.subheader("Descobrir produtos")
    st.caption(
        "Sugestões populares de tecnologia e eletrodomésticos. "
        "Selecione e o sistema busca preços nas lojas e adiciona à watchlist."
    )
    options = catalog_queries()
    selected_catalog = st.multiselect("Sugestões", options, default=options[:3])
    run_cols = st.columns([1.2, 1.2, 3])
    if run_cols[0].button("🔎 Buscar selecionados", width="stretch"):
        if not selected_catalog:
            st.warning("Selecione ao menos uma sugestão.")
        else:
            with st.spinner(f"Buscando {len(selected_catalog)} produto(s) nas lojas..."):
                added, collected = _discover(selected_catalog)
            flash(
                f"{added} produto(s) novo(s) e {collected} oferta(s) coletada(s). "
                "Veja na aba Produtos."
            )
            st.rerun()
    if run_cols[1].button(
        "⚡ Atualizar tudo",
        width="stretch",
        help="Coleta os produtos monitorados, expira cupons vencidos e verifica alertas.",
    ):
        with st.spinner("Atualizando preços, cupons e alertas..."):
            offers = _collect()
            alerts = _check_alerts()
        flash(f"{offers} oferta(s) atualizada(s) e {alerts} alerta(s) gerado(s).")
        st.rerun()
    st.divider()
    st.markdown(
        "**Cupons:** cadastre os códigos reais na aba 🎟️ Cupons. "
        "A descoberta automática de cupons depende de fontes oficiais de cada loja."
    )


# ---------------------------------------------------------------- histórico
with tab_history:
    products = []
    rows = []
    with db() as session:
        products = session.scalars(select(Product).order_by(Product.name)).all()
        if not products:
            st.info("Cadastre um produto para ver o histórico.")
        else:
            choice = st.selectbox(
                "Produto",
                products,
                format_func=lambda product: f"#{product.id} {pretty_title(product.name)}",
            )
            stores = session.scalars(
                select(Listing.store).where(Listing.product_id == choice.id).distinct()
            ).all()
            filters = st.columns([2, 1])
            selected_stores = filters[0].multiselect("Lojas", stores, default=stores)
            period = filters[1].selectbox(
                "Período", ["7 dias", "30 dias", "90 dias", "Tudo"], index=1
            )
            query_history = (
                select(Listing.store, PriceSnapshot.captured_at, PriceSnapshot.total)
                .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
                .where(Listing.product_id == choice.id)
                .order_by(PriceSnapshot.captured_at)
            )
            if period != "Tudo":
                days = int(period.split()[0])
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                query_history = query_history.where(PriceSnapshot.captured_at >= cutoff)
            rows = session.execute(query_history).all()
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
        query_alerts = select(Alert).order_by(Alert.created_at.desc()).limit(100)
        if rule_filter != "todas":
            query_alerts = (
                select(Alert)
                .where(Alert.rule == rule_filter)
                .order_by(Alert.created_at.desc())
                .limit(100)
            )
        alerts = session.scalars(query_alerts).all()
        alert_rows = [
            {
                "rule": alert.rule,
                "message": alert.message,
                "sent": alert.sent,
                "created_at": alert.created_at,
                "product_name": (
                    alert.product.name if alert.product else f"produto #{alert.product_id}"
                ),
            }
            for alert in alerts
        ]
    if not alert_rows:
        st.info("Nenhum alerta gerado ainda.")
    for alert_row in alert_rows:
        status = "✅ enviado" if alert_row["sent"] else "⏳ pendente"
        icon = "🚨" if alert_row["rule"] == "discrepancia" else "📉"
        with st.expander(
            f"{icon} {pretty_title(alert_row['product_name'])} · "
            f"{alert_row['created_at']:%d/%m %H:%M} · {status}"
        ):
            st.markdown(alert_row["message"], unsafe_allow_html=True)

# ---------------------------------------------------------------- cupons
with tab_coupons:
    show_flash()
    left, right = st.columns([1.4, 1])
    with left:
        st.subheader("Cupons cadastrados")
        if st.button("🧹 Expirar cupons vencidos"):
            with db() as session:
                expired = expire_coupons(session)
            flash(f"{expired} cupom(ns) expirado(s).")
            st.rerun()
        with db() as session:
            coupons = session.scalars(select(Coupon).order_by(Coupon.store, Coupon.code)).all()
            coupon_rows = [
                {
                    "id": coupon.id,
                    "store": coupon.store,
                    "code": coupon.code,
                    "kind": coupon.discount_type,
                    "value": float(coupon.discount_value),
                    "minimum": float(coupon.min_purchase or 0),
                    "valid_to": coupon.valid_to,
                    "active": coupon.active,
                }
                for coupon in coupons
            ]
        if coupon_rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Loja": row["store"],
                            "Código": row["code"],
                            "Tipo": row["kind"],
                            "Valor": row["value"],
                            "Mínimo": row["minimum"],
                            "Validade": row["valid_to"],
                            "Ativo": row["active"],
                        }
                        for row in coupon_rows
                    ]
                ),
                hide_index=True,
                width="stretch",
            )
            active = [row for row in coupon_rows if row["active"]]
            if active:
                labels = [f"{row['store']} · {row['code']}" for row in active]
                chosen_label = st.selectbox("Desativar cupom", labels)
                chosen = active[labels.index(chosen_label)]
                if st.button("Desativar cupom selecionado"):
                    with db() as session:
                        coupon = session.get(Coupon, chosen["id"])
                        if coupon:
                            coupon.active = False
                            session.commit()
                    flash("Cupom desativado.")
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
                    flash("Cupom salvo.")
                    st.rerun()
                else:
                    st.warning("Preencha loja, código e valor.")
