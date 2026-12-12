"""Menu e ponto de entrada do aplicativo empacotado (.exe)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path


def _resource_dir() -> Path:
    """Recursos empacotados (dashboard) ficam em _MEIPASS quando congelado."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent


def run_dashboard(headless: bool = False) -> int:
    from streamlit.web import cli as stcli

    script = _resource_dir() / "dashboard" / "app.py"
    if not script.exists():
        print(f"Dashboard nao encontrado em {script}")
        return 1
    sys.argv = [
        "streamlit",
        "run",
        str(script),
        "--global.developmentMode=false",
        f"--server.headless={'true' if headless else 'false'}",
    ]
    try:
        return stcli.main()
    except KeyboardInterrupt:
        return 0


def run_scheduler() -> None:
    from app.scheduler import main as scheduler_main

    try:
        scheduler_main()
    except KeyboardInterrupt:
        pass


def collect_now() -> None:
    from app.collection import collect_watchlist
    from app.config import get_settings
    from app.db import SessionLocal, init_db

    init_db()
    session = SessionLocal()
    try:
        count = asyncio.run(collect_watchlist(session, get_settings()))
        print(f"Coleta concluida: {count} oferta(s) registrada(s).")
    finally:
        session.close()


def list_products() -> None:
    from app.cli import cmd_list

    cmd_list(argparse.Namespace())


def add_product() -> None:
    from app.cli import cmd_add

    query = input("Nome do produto para buscar: ").strip()
    if not query:
        return
    target = input("Preco total alvo em R$ (Enter para ignorar): ").strip() or None
    cep = input("CEP para frete (Enter para usar o .env): ").strip() or None
    cmd_add(
        argparse.Namespace(
            query=query, ean=None, brand=None, category=None, target=target, cep=cep
        )
    )


def diagnose() -> None:
    from app.doctor import run_doctor

    run_doctor()


MENU = """
==== Sistema Integrado de Lojas ====
1 - Abrir dashboard (navegador)
2 - Rodar agendador (coleta + alertas)
3 - Coletar precos agora
4 - Listar produtos monitorados
5 - Adicionar produto
6 - Diagnostico (tokens e lojas)
0 - Sair
"""


def menu() -> None:
    while True:
        print(MENU)
        choice = input("Escolha: ").strip()
        if choice == "0":
            return
        try:
            if choice == "1":
                run_dashboard()
            elif choice == "2":
                run_scheduler()
            elif choice == "3":
                collect_now()
            elif choice == "4":
                list_products()
            elif choice == "5":
                add_product()
            elif choice == "6":
                diagnose()
            else:
                print("Opcao invalida.")
        except KeyboardInterrupt:
            print("\nOperacao interrompida.")


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "dashboard":
        raise SystemExit(run_dashboard(headless="--headless" in args))
    if args and args[0] == "scheduler":
        run_scheduler()
        return
    if args and args[0] == "collect":
        collect_now()
        return
    menu()


if __name__ == "__main__":
    main()
