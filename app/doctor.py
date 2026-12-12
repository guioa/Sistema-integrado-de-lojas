"""Diagnóstico de configuração: banco, tokens, Telegram e lojas."""

import asyncio

from sqlalchemy import func, select

from app.config import BASE_DIR, get_settings
from app.collectors import get_adapters
from app.db import SessionLocal, init_db
from app.ml_auth import get_valid_access_token, validate_access_token
from app.models import Coupon, Product, WatchItem
from app.notifier import send_telegram

OK = "[ok]   "
WARN = "[aviso]"
FAIL = "[falha]"


def run_doctor() -> int:
    """Executa as verificações e retorna o número de falhas."""
    settings = get_settings()
    failures = 0

    print("Sistema Integrado de Lojas - diagnostico")
    print("=" * 45)

    env_file = BASE_DIR / ".env"
    if env_file.exists():
        print(f"{OK} .env encontrado em {env_file}")
    else:
        print(f"{WARN} .env nao encontrado em {env_file} (usando padroes)")

    init_db()
    session = SessionLocal()
    try:
        products = session.scalar(select(func.count()).select_from(Product)) or 0
        watches = (
            session.scalar(
                select(func.count()).select_from(WatchItem).where(WatchItem.active.is_(True))
            )
            or 0
        )
        coupons = (
            session.scalar(
                select(func.count()).select_from(Coupon).where(Coupon.active.is_(True))
            )
            or 0
        )
        print(
            f"{OK} Banco: {products} produto(s), {watches} monitorado(s), "
            f"{coupons} cupom(ns) ativo(s)"
        )

        if settings.telegram_bot_token and settings.telegram_chat_id:
            sent = send_telegram(
                "Teste do Sistema Integrado de Lojas: alertas configurados.",
                settings.telegram_bot_token,
                settings.telegram_chat_id,
                settings.request_timeout,
            )
            if sent:
                print(f"{OK} Telegram: mensagem de teste enviada")
            else:
                failures += 1
                print(f"{FAIL} Telegram: nao foi possivel enviar (token/chat_id invalidos?)")
        else:
            print(
                f"{WARN} Telegram nao configurado "
                "(SIL_TELEGRAM_BOT_TOKEN / SIL_TELEGRAM_CHAT_ID)"
            )

        ml_token = get_valid_access_token(session, settings)
        if ml_token:
            nickname = validate_access_token(ml_token, settings.request_timeout)
            if nickname:
                print(f"{OK} Mercado Livre: token valido ({nickname})")
            else:
                failures += 1
                print(f"{FAIL} Mercado Livre: token invalido/expirado - rode: sil ml-login")
        else:
            print(f"{WARN} Mercado Livre sem token - rode: sil ml-login")

        adapters = get_adapters(settings, session)
        print(f"{OK} Lojas implementadas: {', '.join(adapters)}")
        for name, adapter in adapters.items():
            if name == "mercadolivre" and not ml_token:
                print(f"{WARN} {name}: busca ignorada (sem token)")
                continue
            try:
                offers = asyncio.run(adapter.search("geladeira"))
            except Exception as exc:  # noqa: BLE001 - diagnostico nao deve quebrar
                print(f"{WARN} {name}: busca falhou ({type(exc).__name__})")
                continue
            if offers:
                print(f"{OK} {name}: busca respondeu ({len(offers)} ofertas)")
            else:
                print(f"{WARN} {name}: busca sem ofertas (antibot ou termo sem resultado?)")
    finally:
        session.close()

    print("=" * 45)
    print("Diagnostico concluido." if failures == 0 else f"{failures} falha(s) encontrada(s).")
    return failures
