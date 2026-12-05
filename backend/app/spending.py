"""Gastos das notas por mercado e por produto (comparação contra o histórico do próprio casal)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Receipt, ReceiptItem, Store
from app.periods import month_start, receipts_in, shift_month
from app.repository import month_bounds, normalize_text
from app.services.validation import money


def receipt_summary(r: Receipt) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "store": r.store.name if r.store else None,
        "purchased_at": r.purchased_at,
        "total_amount": r.total_amount,
        "category": r.category,
        "items_count": len(r.items),
    }


def stores_in_month(session: Session, month: date, tz: str, category: Optional[str] = None) -> list[dict[str, Any]]:
    q = (
        select(Store.id, Store.name, func.sum(Receipt.total_amount), func.count(Receipt.id))
        .join(Store, Receipt.store_id == Store.id)
        .where(receipts_in(month_start(month), tz))
        .group_by(Store.id, Store.name)
        .order_by(func.sum(Receipt.total_amount).desc())
    )
    if category:
        q = q.where(Receipt.category == category)
    return [
        {"store_id": str(sid), "store": name, "total": money(Decimal(t)), "count": int(c)}
        for sid, name, t, c in session.execute(q)
    ]


def products_in_month(
    session: Session,
    month: date,
    tz: str,
    q: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = (
        select(
            ReceiptItem.normalized_name,
            func.max(ReceiptItem.product_name),
            func.sum(ReceiptItem.total_price),
            func.sum(ReceiptItem.quantity),
            func.max(ReceiptItem.unit),
            func.count(ReceiptItem.id),
        )
        .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
        .where(receipts_in(month_start(month), tz))
        .group_by(ReceiptItem.normalized_name)
        .order_by(func.sum(ReceiptItem.total_price).desc())
        .limit(limit)
    )
    if category:
        stmt = stmt.where(Receipt.category == category)
    if q and normalize_text(q):
        stmt = stmt.where(ReceiptItem.normalized_name.contains(normalize_text(q)))
    return [
        {"key": key, "name": name, "total": money(Decimal(t)), "quantity": Decimal(qty).normalize(),
         "unit": unit, "count": int(c)}
        for key, name, t, qty, unit, c in session.execute(stmt)
    ]


def _unit_price(item: ReceiptItem) -> Optional[Decimal]:
    if item.unit_price:
        return Decimal(item.unit_price).quantize(Decimal("0.01"))
    if item.quantity:
        return money(Decimal(item.total_price) / Decimal(item.quantity))
    return None


def product_history(session: Session, key: str, tz: str, today: date, months: int = 12) -> dict[str, Any]:
    """Compras do produto (nome normalizado) nos últimos `months` meses, mais recente primeiro."""
    this_month = month_start(today)
    since, _ = month_bounds(*_ym(shift_month(this_month, -(months - 1))), tz)
    rows = session.execute(
        select(ReceiptItem, Receipt.purchased_at, Store.name)
        .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
        .outerjoin(Store, Receipt.store_id == Store.id)
        .where(ReceiptItem.normalized_name == key, Receipt.purchased_at >= since)
        .order_by(Receipt.purchased_at.desc())
    ).all()

    def month_total(month: date) -> dict[str, Decimal]:
        start, end = month_bounds(*_ym(month), tz)
        picked = [i for i, when, _ in rows if start <= _aware(when, start) < end]
        return {
            "total": money(sum((Decimal(i.total_price) for i in picked), Decimal(0))),
            "quantity": sum((Decimal(i.quantity) for i in picked), Decimal(0)).normalize(),
        }

    purchases = [
        {
            "receipt_id": str(i.receipt_id),
            "purchased_at": when,
            "store": store,
            "quantity": Decimal(i.quantity).normalize(),
            "unit": i.unit,
            "unit_price": _unit_price(i),
            "total": Decimal(i.total_price),
        }
        for i, when, store in rows
    ]
    priced = [p for p in purchases if p["unit_price"] is not None]
    cheapest = min(priced, key=lambda p: p["unit_price"]) if priced else None
    from app import consumo  # evita import circular (consumo usa periods/repository)

    all_time = consumo.purchases(session, [key], tz)
    duration = consumo.duration(all_time, today=today)
    by_store = consumo.cheapest(all_time)["by_store"]
    return {
        "key": key,
        "name": rows[0][0].product_name if rows else key,
        "this_month": month_total(this_month),
        "last_month": month_total(shift_month(this_month, -1)),
        "purchases": purchases,
        "cheapest": cheapest,
        "duration": duration,
        "by_store": by_store,
    }


def _ym(month: date) -> tuple[int, int]:
    return month.year, month.month


def _aware(value, ref):
    """SQLite devolve datetime sem fuso; trata como o fuso da referência."""
    return value if value.tzinfo else value.replace(tzinfo=ref.tzinfo)
