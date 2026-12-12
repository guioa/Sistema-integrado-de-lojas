import logging

import httpx

log = logging.getLogger(__name__)


def send_telegram(text: str, token: str, chat_id: str, timeout: float = 20.0) -> bool:
    """Envia mensagem pelo Telegram. Sem token configurado, apenas registra no log."""
    if not token or not chat_id:
        log.warning("Telegram não configurado; alerta mantido apenas no banco.")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        response = httpx.post(
            url,
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=timeout,
        )
        response.raise_for_status()
        return True
    except httpx.HTTPStatusError as exc:
        # Não logar a URL: ela contém o token do bot.
        log.error("Telegram respondeu HTTP %s", exc.response.status_code)
        return False
    except httpx.HTTPError as exc:
        log.error("Falha de rede ao enviar mensagem no Telegram (%s)", type(exc).__name__)
        return False
