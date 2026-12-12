"""Formatação de exibição: nomes de lojas, títulos e preços."""

import re
from decimal import Decimal

STORE_LABELS = {
    "mercadolivre": "Mercado Livre",
    "americanas": "Americanas",
    "carrefour": "Carrefour",
    "kabum": "KaBuM!",
    "aliexpress": "AliExpress",
    "amazon": "Amazon",
    "magalu": "Magazine Luiza",
    "casasbahia": "Casas Bahia",
    "fastshop": "Fast Shop",
    "shopee": "Shopee",
}

_KEEP_UPPER = {
    "tv",
    "4k",
    "8k",
    "uhd",
    "qled",
    "oled",
    "led",
    "ssd",
    "hd",
    "gb",
    "tb",
    "kg",
    "ml",
    "w",
    "v",
    "usb",
    "hdmi",
    "wifi",
    "nfc",
    "gps",
    "rca",
    "rpm",
    "btu",
    "btus",
    "pix",
    "cnpj",
    "cpf",
    "l",
    "mm",
    "cm",
    "pol",
}
_CONNECTORS = {"de", "da", "do", "das", "dos", "e", "com", "para", "em", "por", "no", "na"}


def store_label(store: str) -> str:
    return STORE_LABELS.get(store.lower(), store.replace("_", " ").title())


def format_brl(value) -> str:
    if value is None:
        return "-"
    text = f"{Decimal(str(value)):,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def pretty_title(text: str) -> str:
    """Deixa títulos de produto legíveis: sem CAIXA ALTA, preservando siglas e modelos."""
    if not text:
        return ""
    result: list[str] = []
    for index, word in enumerate(re.split(r"\s+", text.strip())):
        clean = re.sub(r"[^A-Za-z0-9+]", "", word)
        key = clean.lower()
        if not clean:
            continue
        if key in _CONNECTORS and index > 0:
            result.append(key)
        elif key in _KEEP_UPPER or any(char.isdigit() for char in clean):
            result.append(word.upper() if word.islower() else word)
        else:
            result.append(clean[:1].upper() + clean[1:].lower())
    return " ".join(result)
