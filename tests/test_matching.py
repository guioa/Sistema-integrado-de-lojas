from app.matching import canonical_gtin, extract_gtin, normalize_title, title_similarity


def test_normalize_title():
    assert normalize_title("Geladeira Frost Free 400L Inox!") == "geladeira frost free 400l inox"


def test_normalize_title_synonyms():
    assert normalize_title("Airfryer 5L") == "air fryer 5l"
    assert normalize_title("Refrigerador 300L") == "geladeira 300l"
    assert normalize_title("TV 50 polegadas") == "televisao 50 polegadas"


def test_canonical_gtin_valid():
    assert canonical_gtin("7894900011517") == "07894900011517"
    assert canonical_gtin("789-4900-011517") == "07894900011517"


def test_canonical_gtin_invalid():
    assert canonical_gtin("7894900011518") is None
    assert canonical_gtin(None) is None
    assert canonical_gtin("123") is None


def test_extract_gtin_from_text():
    assert extract_gtin("EAN: 7894900011517; cor: preta") == "07894900011517"
    assert extract_gtin("sem código aqui") is None


def test_title_similarity():
    assert (
        title_similarity("Geladeira Frost Free 400L Inox", "Geladeira Frost Free 400 Litros Inox")
        > 70
    )
    assert title_similarity("Geladeira Frost Free 400L", "Fone Bluetooth Sony") < 40


def test_title_similarity_rejects_accessory():
    assert (
        title_similarity(
            "capa para geladeira frost free 400l inox", "geladeira frost free 400l inox"
        )
        == 0
    )
    assert (
        title_similarity(
            "controle remoto para tv 50 polegadas", "tv 50 polegadas 4k"
        )
        == 0
    )
