from app.catalog import add_catalog_product, catalog_queries, is_catalogued


def test_catalog_queries():
    tech = catalog_queries("tech")
    assert "fone bluetooth" in tech
    assert all("geladeira" not in query for query in tech)
    assert len(catalog_queries()) == len(set(catalog_queries()))


def test_add_catalog_product_dedupes(session):
    first = add_catalog_product(session, "fone bluetooth")
    assert first is not None
    assert is_catalogued(session, "Fone Bluetooth")
    second = add_catalog_product(session, "fone bluetooth")
    assert second is None
