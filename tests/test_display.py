from decimal import Decimal

from app.display import format_brl, pretty_title, store_label


def test_store_label():
    assert store_label("mercadolivre") == "Mercado Livre"
    assert store_label("kabum") == "KaBuM!"
    assert store_label("desconhecida") == "Desconhecida"


def test_format_brl():
    assert format_brl(Decimal("1234.5")) == "R$ 1.234,50"
    assert format_brl(None) == "-"


def test_pretty_title():
    assert (
        pretty_title("GELADEIRA ESMALTEC 276L COMPRESSOR INVERTER")
        == "Geladeira Esmaltec 276L Compressor Inverter"
    )
    assert pretty_title("geladeira frost free inox") == "Geladeira Frost Free Inox"
    assert pretty_title("TV 50 polegadas 4K") == "TV 50 Polegadas 4K"
    assert pretty_title("") == ""
