import re
import unicodedata

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product

# Primeiro token típico de acessório/peça, não do produto principal.
_ACCESSORY_HEADS = {
    "adaptador",
    "bandeja",
    "cabo",
    "capa",
    "carregador",
    "cesto",
    "controle",
    "filtro",
    "gaveta",
    "kit",
    "organizador",
    "peca",
    "pelicula",
    "prateleira",
    "protetor",
    "suporte",
}

# Sinônimos comuns entre vitrines de lojas diferentes.
_SYNONYMS = {
    "airfryer": "air fryer",
    "celular": "smartphone",
    "lavadora": "maquina de lavar",
    "microondas": "micro ondas",
    "refrigerador": "geladeira",
    "refrigeradora": "geladeira",
    "televisor": "televisao",
    "tv": "televisao",
}


def normalize_title(title: str) -> str:
    """Minúsculas, sem acentos e sem pontuação, para comparação de títulos."""
    if not title:
        return ""
    decomposed = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    decomposed = decomposed.lower()
    decomposed = re.sub(r"[^a-z0-9]+", " ", decomposed)
    tokens: list[str] = []
    for token in decomposed.split():
        tokens.extend(_SYNONYMS.get(token, token).split())
    return " ".join(tokens)


def _gtin_checksum_ok(digits: str) -> bool:
    if len(digits) not in (8, 12, 13, 14):
        return False
    body, check_digit = digits[:-1], int(digits[-1])
    total = 0
    for position, char in enumerate(reversed(body)):
        weight = 3 if position % 2 == 0 else 1
        total += int(char) * weight
    return (10 - total % 10) % 10 == check_digit


def canonical_gtin(raw: str | None) -> str | None:
    """Valida o dígito verificador e normaliza para GTIN-14 (compara entre lojas)."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if not _gtin_checksum_ok(digits):
        return None
    return digits.zfill(14)


def extract_gtin(text: str | None) -> str | None:
    """Procura um GTIN válido dentro de um texto livre."""
    if not text:
        return None
    for match in re.finditer(r"(?<!\d)(\d{8,14})(?!\d)", str(text)):
        gtin = canonical_gtin(match.group(1))
        if gtin:
            return gtin
    return None


def title_similarity(first: str, second: str) -> float:
    tokens_a = normalize_title(first).split()
    tokens_b = normalize_title(second).split()
    if not tokens_a or not tokens_b:
        return 0.0
    # Evita casar acessório ("capa para geladeira...") com o produto em si.
    if (tokens_a[0] in _ACCESSORY_HEADS) != (tokens_b[0] in _ACCESSORY_HEADS):
        return 0.0
    return fuzz.token_set_ratio(" ".join(tokens_a), " ".join(tokens_b))


_UNIT_RE = re.compile(r"^(\d+(?:[.,]\d+)?)(l|ml|kg|g|w|v|pol|btus?)$")
_UNIT_PAIRS = {
    "litro": "l",
    "litros": "l",
    "polegada": "pol",
    "polegadas": "pol",
    "porta": "portas",
    "portas": "portas",
    "btu": "btu",
    "btus": "btu",
}


def _number_units(tokens: list[str]) -> dict[str, set[str]]:
    units: dict[str, set[str]] = {}
    for index, token in enumerate(tokens):
        match = _UNIT_RE.match(token)
        if match:
            units.setdefault(match.group(2), set()).add(match.group(1))
            continue
        if token in _UNIT_PAIRS and index > 0:
            previous = tokens[index - 1]
            if previous.replace(".", "").isdigit():
                units.setdefault(_UNIT_PAIRS[token], set()).add(previous)
    return units


def numeric_conflict(first: str, second: str) -> bool:
    """True quando os dois títulos discordam numa medida (ex.: 400L vs 500L, 110V vs 220V)."""
    units_a = _number_units(normalize_title(first).split())
    units_b = _number_units(normalize_title(second).split())
    for unit in units_a.keys() & units_b.keys():
        if units_a[unit] != units_b[unit]:
            return True
    return False


def same_product_title(first: str, second: str, threshold: int = 95) -> bool:
    """Considera dois títulos como o mesmo produto (mesmo tipo, medidas compatíveis)."""
    tokens_a = normalize_title(first).split()
    tokens_b = normalize_title(second).split()
    if not tokens_a or not tokens_b:
        return False
    if tokens_a[0] != tokens_b[0]:
        return False
    if abs(len(tokens_a) - len(tokens_b)) > 3:
        return False
    if numeric_conflict(first, second):
        return False
    return fuzz.token_set_ratio(" ".join(tokens_a), " ".join(tokens_b)) >= threshold


def find_product(
    session: Session,
    ean: str | None,
    title: str,
    brand: str | None = None,
    threshold: int = 90,
) -> Product | None:
    """Encontra um produto existente: EAN primeiro, similaridade de título depois."""
    if ean:
        found = session.scalar(select(Product).where(Product.ean == ean))
        if found:
            return found

    normalized = normalize_title(title)
    normalized_brand = normalize_title(brand) if brand else ""
    best: Product | None = None
    best_score = 0.0
    for product in session.scalars(select(Product)).all():
        score = fuzz.token_set_ratio(normalized, normalize_title(product.name))
        if normalized_brand and normalized_brand not in normalize_title(product.name):
            score -= 5
        if score > best_score:
            best, best_score = product, score
    return best if best_score >= threshold else None
