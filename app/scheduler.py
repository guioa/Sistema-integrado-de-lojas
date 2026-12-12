import asyncio
import logging
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler

from app.alerts import run_alert_check
from app.collection import collect_watchlist
from app.config import get_settings
from app.coupons import expire_coupons
from app.db import SessionLocal, init_db

log = logging.getLogger(__name__)


def job_collect() -> None:
    session = SessionLocal()
    try:
        count = asyncio.run(collect_watchlist(session, get_settings()))
        log.info("Coleta concluída: %s oferta(s) registrada(s)", count)
    finally:
        session.close()


def job_alerts() -> None:
    session = SessionLocal()
    try:
        expire_coupons(session)
        count = run_alert_check(session, get_settings())
        log.info("Alertas gerados: %s", count)
    finally:
        session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx loga URLs em INFO; a URL do Telegram contém o token do bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    init_db()
    settings = get_settings()
    scheduler = BlockingScheduler()
    scheduler.add_job(
        job_collect,
        "interval",
        hours=settings.collect_interval_hours,
        next_run_time=datetime.now(),
    )
    scheduler.add_job(job_alerts, "interval", minutes=30)
    log.info("Agendador iniciado: coleta a cada %s h", settings.collect_interval_hours)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
