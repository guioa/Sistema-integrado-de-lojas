"""Navegador headless para lojas que bloqueiam requisições HTTP simples."""

import importlib.util

DEFAULT_TIMEOUT_MS = 90_000


def playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


async def fetch_html(
    url: str,
    user_agent: str = "",
    wait_ms: int = 4_000,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    headless: bool = True,
) -> str:
    """Abre a URL em um Chromium headless e devolve o HTML já renderizado."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless, args=["--disable-blink-features=AutomationControlled"]
        )
        try:
            options = {
                "locale": "pt-BR",
                "timezone_id": "America/Sao_Paulo",
                "viewport": {"width": 1366, "height": 900},
            }
            if user_agent:
                options["user_agent"] = user_agent
            context = await browser.new_context(**options)
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            await page.wait_for_timeout(wait_ms)
            return await page.content()
        finally:
            await browser.close()
