from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api import app, get_db
from app.models import Product, WatchItem


def test_watch_reuses_product_and_watch(session):
    app.dependency_overrides[get_db] = lambda: session
    try:
        client = TestClient(app)
        first = client.post(
            "/watch",
            json={
                "name": "Geladeira Teste",
                "ean": "7894900011517",
                "target_total_price": "3000",
            },
        )
        second = client.post(
            "/watch",
            json={"name": "Geladeira Teste 2", "ean": "789-4900-011517", "cep": "01310-100"},
        )
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["product_id"] == second.json()["product_id"]
        assert first.json()["watch_id"] == second.json()["watch_id"]
        assert session.scalar(select(func.count()).select_from(Product)) == 1
        assert session.scalar(select(func.count()).select_from(WatchItem)) == 1
    finally:
        app.dependency_overrides.clear()


def test_watch_canonicalizes_ean(session):
    app.dependency_overrides[get_db] = lambda: session
    try:
        client = TestClient(app)
        response = client.post(
            "/watch", json={"name": "Produto", "ean": "789-4900-011517"}
        )
        assert response.status_code == 201
        product = session.get(Product, response.json()["product_id"])
        assert product is not None
        assert product.ean == "07894900011517"
    finally:
        app.dependency_overrides.clear()
