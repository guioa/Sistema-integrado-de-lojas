import argparse
import asyncio
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from app.alerts import latest_snapshots_by_store, run_alert_check
from app.collection import collect_product, collect_watchlist
from app.config import get_settings
from app.coupons import add_coupon, expire_coupons
from app.db import SessionLocal, init_db
from app.matching import canonical_gtin
from app.models import Coupon, Listing, PriceSnapshot, Product, WatchItem


def _session():
    init_db()
    return SessionLocal()


def _parse_local_datetime(value: str) -> datetime:
    """Aceita ISO com ou sem timezone; sem timezone assume horário local."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(timezone.utc)


def cmd_init_db(args: argparse.Namespace) -> None:
    init_db()
    print("Banco inicializado.")


def cmd_add(args: argparse.Namespace) -> None:
    settings = get_settings()
    session = _session()
    try:
        ean = canonical_gtin(args.ean) if args.ean else None
        product = session.scalar(select(Product).where(Product.ean == ean)) if ean else None
        if product is None:
            product = Product(name=args.query, brand=args.brand, ean=ean, category=args.category)
            session.add(product)
            session.flush()
        watch = session.scalar(
            select(WatchItem).where(
                WatchItem.product_id == product.id, WatchItem.active.is_(True)
            )
        )
        if watch is None:
            watch = WatchItem(product_id=product.id)
            session.add(watch)
        if args.target:
            watch.target_total_price = Decimal(args.target)
        if args.cep:
            watch.cep = args.cep
        session.commit()
        print(f"Produto #{product.id} adicionado à watchlist: {product.name}")
        count = asyncio.run(collect_product(session, product, settings))
        print(f"Coleta inicial: {count} loja(s) com oferta registrada.")
        cmd_list(args)
    finally:
        session.close()


def cmd_collect(args: argparse.Namespace) -> None:
    settings = get_settings()
    session = _session()
    try:
        count = asyncio.run(collect_watchlist(session, settings))
        print(f"Coleta concluída: {count} oferta(s) registrada(s).")
    finally:
        session.close()


def cmd_check_alerts(args: argparse.Namespace) -> None:
    settings = get_settings()
    session = _session()
    try:
        expire_coupons(session)
        count = run_alert_check(session, settings)
        print(f"{count} alerta(s) gerado(s).")
    finally:
        session.close()


def cmd_doctor(args: argparse.Namespace) -> None:
    from app.doctor import run_doctor

    raise SystemExit(run_doctor())


def cmd_ml_login(args: argparse.Namespace) -> None:

    from urllib.parse import parse_qs, urlparse

    from app.ml_auth import authorization_url, exchange_code

    settings = get_settings()
    if not (settings.ml_client_id and settings.ml_client_secret):
        print("Configure SIL_ML_CLIENT_ID e SIL_ML_CLIENT_SECRET no .env antes de autorizar.")
        return
    session = _session()
    try:
        code = args.code
        if not code:
            url = authorization_url(settings, args.redirect_uri)
            print("1) Abra a URL abaixo no navegador e autorize o app:")
            print(url)
            print("2) Voce sera redirecionado; copie o parametro 'code' da URL final.")
            code = input("Cole o code (ou a URL completa): ").strip()
        if "code=" in code:
            code = parse_qs(urlparse(code).query).get("code", [code])[0]
        if not code:
            print("Nenhum code informado.")
            return
        exchange_code(session, settings, code, args.redirect_uri)
        print("Autorizado! O token do Mercado Livre sera renovado automaticamente.")
    finally:
        session.close()


def cmd_catalog(args: argparse.Namespace) -> None:
    from app.catalog import CATALOG

    for item in CATALOG:
        print(f"{item['category']:16s} {item['query']}")


def cmd_discover(args: argparse.Namespace) -> None:
    from app.catalog import catalog_queries, discover_and_collect

    settings = get_settings()
    session = _session()
    try:
        queries = catalog_queries(args.category)[: args.limit]
        if not queries:
            print("Nenhuma sugestao no catalogo para esse filtro.")
            return
        added, collected = asyncio.run(discover_and_collect(session, settings, queries))
        print(f"Produtos novos: {added}; ofertas coletadas: {collected}.")
    finally:
        session.close()


def cmd_list(args: argparse.Namespace) -> None:
    session = _session()
    try:
        watches = session.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
        if not watches:
            print('Watchlist vazia. Use: sil add --query "produto"')
            return
        for watch in watches:
            product = watch.product
            latest = latest_snapshots_by_store(session, product.id)
            target = f"  (alvo: R$ {watch.target_total_price})" if watch.target_total_price else ""
            print(f"\n#{product.id} {product.name}{target}")
            if not latest:
                print("  sem ofertas coletadas ainda")
                continue
            for store, snapshot in sorted(latest.items(), key=lambda item: item[1].total):
                extras = []
                if snapshot.shipping_cost is not None:
                    extras.append(f"frete R$ {snapshot.shipping_cost}")
                if snapshot.coupon_code:
                    extras.append(f"cupom {snapshot.coupon_code}")
                if snapshot.tax_estimate:
                    extras.append(f"imposto R$ {snapshot.tax_estimate}")
                detail = f" ({', '.join(extras)})" if extras else ""
                print(f"  {store:15s} total R$ {snapshot.total:>10}{detail}")
    finally:
        session.close()


def cmd_history(args: argparse.Namespace) -> None:
    session = _session()
    try:
        rows = session.execute(
            select(Listing.store, PriceSnapshot)
            .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
            .where(Listing.product_id == args.product_id)
            .order_by(PriceSnapshot.captured_at)
        ).all()
        if not rows:
            print("Sem histórico para esse produto.")
            return
        for store, snapshot in rows:
            print(
                f"{snapshot.captured_at:%Y-%m-%d %H:%M} {store:15s} "
                f"preço R$ {snapshot.price:>10} total R$ {snapshot.total:>10}"
            )
    finally:
        session.close()


def cmd_coupon(args: argparse.Namespace) -> None:
    session = _session()
    try:
        if args.coupon_action == "add":
            valid_to = _parse_local_datetime(args.valid_to) if args.valid_to else None
            coupon = add_coupon(
                session,
                store=args.store,
                code=args.code,
                discount_type=args.type,
                discount_value=Decimal(args.value),
                description=args.description,
                min_purchase=Decimal(args.min or "0"),
                valid_to=valid_to,
            )
            print(f"Cupom {coupon.code} ({coupon.store}) salvo.")
        elif args.coupon_action == "list":
            coupons = session.scalars(select(Coupon).order_by(Coupon.store, Coupon.code)).all()
            if not coupons:
                print("Nenhum cupom cadastrado.")
                return
            for coupon in coupons:
                status = "ativo" if coupon.active else "inativo"
                minimum = coupon.min_purchase or Decimal("0")
                print(
                    f"{coupon.store:15s} {coupon.code:20s} {coupon.discount_type} "
                    f"{coupon.discount_value} (min R$ {minimum}) [{status}]"
                )
        elif args.coupon_action == "remove":
            coupon = session.scalar(
                select(Coupon).where(
                    Coupon.store == args.store.lower(), Coupon.code == args.code
                )
            )
            if coupon:
                coupon.active = False
                session.commit()
                print("Cupom desativado.")
            else:
                print("Cupom não encontrado.")
    finally:
        session.close()


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("app.api:app", host=args.host, port=args.port)


def cmd_scheduler(args: argparse.Namespace) -> None:
    from app.scheduler import main as scheduler_main

    scheduler_main()


def cmd_dashboard(args: argparse.Namespace) -> None:
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", "dashboard/app.py"],
        check=False,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sil", description="Sistema integrado de monitoramento de preços"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Cria o banco de dados").set_defaults(func=cmd_init_db)

    add = sub.add_parser("add", help="Adiciona um produto à watchlist e coleta ofertas iniciais")
    add.add_argument("--query", required=True, help="Nome do produto para buscar nas lojas")
    add.add_argument("--ean", help="Código de barras (GTIN/EAN)")
    add.add_argument("--brand")
    add.add_argument("--category", choices=["tech", "eletrodomestico"])
    add.add_argument("--target", help="Preço total alvo em R$")
    add.add_argument("--cep")
    add.set_defaults(func=cmd_add)

    collect = sub.add_parser("collect", help="Coleta preços de todos os produtos monitorados")
    collect.set_defaults(func=cmd_collect)

    alerts = sub.add_parser("check-alerts", help="Avalia regras e envia alertas")
    alerts.set_defaults(func=cmd_check_alerts)

    doctor = sub.add_parser("doctor", help="Diagnostica banco, tokens e lojas")
    doctor.set_defaults(func=cmd_doctor)

    ml_login = sub.add_parser("ml-login", help="Autoriza o Mercado Livre (OAuth)")
    ml_login.add_argument("--redirect-uri", default="http://localhost:8080/callback")
    ml_login.add_argument("--code", help="Code da autorizacao (se ja tiver)")
    ml_login.set_defaults(func=cmd_ml_login)

    catalog = sub.add_parser("catalog", help="Lista o catalogo curado de sugestoes")
    catalog.set_defaults(func=cmd_catalog)

    discover = sub.add_parser("discover", help="Adiciona produtos do catalogo e coleta precos")
    discover.add_argument("--limit", type=int, default=5)
    discover.add_argument("--category", choices=["tech", "eletrodomestico"])
    discover.set_defaults(func=cmd_discover)

    listing = sub.add_parser("list", help="Mostra a watchlist com os últimos totais")
    listing.set_defaults(func=cmd_list)

    history = sub.add_parser("history", help="Histórico de preços de um produto")
    history.add_argument("--product-id", type=int, required=True)
    history.set_defaults(func=cmd_history)

    coupon = sub.add_parser("coupon", help="Gerencia cupons")
    coupon_sub = coupon.add_subparsers(dest="coupon_action", required=True)
    coupon_add = coupon_sub.add_parser("add")
    coupon_add.add_argument("--store", required=True)
    coupon_add.add_argument("--code", required=True)
    coupon_add.add_argument("--type", choices=["percent", "fixed", "shipping"], required=True)
    coupon_add.add_argument("--value", required=True)
    coupon_add.add_argument("--min", dest="min")
    coupon_add.add_argument("--description")
    coupon_add.add_argument("--valid-to", dest="valid_to", help="ISO ex: 2026-12-31T23:59")
    coupon_sub.add_parser("list")
    coupon_remove = coupon_sub.add_parser("remove")
    coupon_remove.add_argument("--store", required=True)
    coupon_remove.add_argument("--code", required=True)
    coupon.set_defaults(func=cmd_coupon)

    serve = sub.add_parser("serve", help="Sobe a API FastAPI")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    scheduler = sub.add_parser("scheduler", help="Roda o agendador (coleta + alertas)")
    scheduler.set_defaults(func=cmd_scheduler)

    dashboard = sub.add_parser("dashboard", help="Abre o dashboard Streamlit")
    dashboard.set_defaults(func=cmd_dashboard)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
