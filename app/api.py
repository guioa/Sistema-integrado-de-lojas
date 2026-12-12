from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.alerts import latest_snapshots_by_store
from app.db import SessionLocal, init_db
from app.matching import canonical_gtin
from app.models import Alert, Listing, PriceSnapshot, Product, WatchItem


def _iso_utc(value: datetime) -> str:
    """SQLite perde o timezone; serializa sempre com offset UTC explícito."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Sistema Integrado de Lojas", version="0.1.0", lifespan=lifespan)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/watchlist")
def watchlist(db: Session = Depends(get_db)) -> dict:
    items = []
    watches = db.scalars(select(WatchItem).where(WatchItem.active.is_(True))).all()
    for watch in watches:
        product = watch.product
        latest = latest_snapshots_by_store(db, product.id)
        items.append(
            {
                "product_id": product.id,
                "name": product.name,
                "ean": product.ean,
                "target_total_price": (
                    float(watch.target_total_price) if watch.target_total_price else None
                ),
                "stores": {
                    store: {
                        "total": float(snapshot.total),
                        "price": float(snapshot.price),
                        "shipping": (
                            float(snapshot.shipping_cost)
                            if snapshot.shipping_cost is not None
                            else None
                        ),
                        "tax": float(snapshot.tax_estimate),
                        "coupon": snapshot.coupon_code,
                        "captured_at": _iso_utc(snapshot.captured_at),
                    }
                    for store, snapshot in latest.items()
                },
            }
        )
    return {"items": items}


@app.get("/products/{product_id}/history")
def history(
    product_id: int, store: Optional[str] = None, db: Session = Depends(get_db)
) -> dict:
    if db.get(Product, product_id) is None:
        raise HTTPException(status_code=404, detail="Produto não encontrado")
    query = (
        select(Listing.store, PriceSnapshot)
        .join(PriceSnapshot, PriceSnapshot.listing_id == Listing.id)
        .where(Listing.product_id == product_id)
        .order_by(PriceSnapshot.captured_at)
    )
    if store:
        query = query.where(Listing.store == store)
    rows = db.execute(query).all()
    return {
        "product_id": product_id,
        "snapshots": [
            {
                "store": store_name,
                "price": float(snapshot.price),
                "total": float(snapshot.total),
                "captured_at": _iso_utc(snapshot.captured_at),
            }
            for store_name, snapshot in rows
        ],
    }


@app.get("/alerts")
def alerts(limit: int = 50, db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": alert.id,
                "product_id": alert.product_id,
                "rule": alert.rule,
                "message": alert.message,
                "sent": alert.sent,
                "created_at": _iso_utc(alert.created_at),
            }
            for alert in rows
        ]
    }


class WatchCreate(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    ean: Optional[str] = None
    brand: Optional[str] = None
    target_total_price: Optional[Decimal] = None
    cep: Optional[str] = None


@app.post("/watch", status_code=201)
def create_watch(payload: WatchCreate, db: Session = Depends(get_db)) -> dict:
    ean = canonical_gtin(payload.ean) if payload.ean else None
    product = db.scalar(select(Product).where(Product.ean == ean)) if ean else None
    if product is None:
        product = Product(name=payload.name, brand=payload.brand, ean=ean)
        db.add(product)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Produto com esse EAN já existe") from None

    watch = db.scalar(
        select(WatchItem).where(
            WatchItem.product_id == product.id, WatchItem.active.is_(True)
        )
    )
    if watch is None:
        watch = WatchItem(product_id=product.id)
        db.add(watch)
    if payload.target_total_price is not None:
        watch.target_total_price = payload.target_total_price
    if payload.cep:
        watch.cep = payload.cep
    db.commit()
    return {"product_id": product.id, "watch_id": watch.id}
