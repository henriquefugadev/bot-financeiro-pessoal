"""Métricas de consumo: mercado e combustível.

Tudo aqui é determinístico (SQL + aritmética), sem LLM. O assistente de IA e o
servidor MCP só chamam estas funções e repassam o resultado: número sempre vem daqui.

Perguntas que isto responde:
- quanto gastei na semana / no mês, e com o quê (categoria de nota, categoria de item, itens)
- quando comprei um produto (histórico)
- qual vez saiu mais barato e onde
- quanto tempo dura um produto (intervalo entre compras / quantidade comprada)
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Iterable, Optional, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import FuelFillup, Receipt, ReceiptItem, Store
from app.periods import period_range, receipts_between
from app.repository import strip_accents
from app.services.validation import money

ZERO = Decimal("0.00")

# ------------------------------------------------------------------ categorias
MERCADO = "Mercado"
COMBUSTIVEL = "Combustível"
RECEIPT_CATEGORIES = (MERCADO, COMBUSTIVEL)

ITEM_CATEGORIES = (
    "Hortifruti", "Carnes e ovos", "Laticínios", "Padaria", "Mercearia", "Bebidas",
    "Limpeza", "Higiene", "Congelados", "Combustível", "Outros",
)
_ITEM_KEYS = {strip_accents(c).lower(): c for c in ITEM_CATEGORIES}
_RECEIPT_KEYS = {strip_accents(c).lower(): c for c in RECEIPT_CATEGORIES}


def _key(text: str) -> str:
    return strip_accents(" ".join(text.split())).lower()


def normalize_receipt_category(raw: Optional[str]) -> str:
    """'combustivel' -> 'Combustível'. Só existem as duas categorias de nota."""
    found = _RECEIPT_KEYS.get(_key(raw or ""))
    if not found:
        raise ValueError(f"categoria inválida: {raw!r} (use {' ou '.join(RECEIPT_CATEGORIES)})")
    return found


def normalize_item_category(raw: Optional[str]) -> Optional[str]:
    """Categoria do item vinda do Gemini. Vazio = None; fora da lista = 'Outros'."""
    if not raw or not str(raw).strip():
        return None
    return _ITEM_KEYS.get(_key(str(raw)), "Outros")


# ------------------------------------------------------------------ gasto no período
def _fuel_between(start: date, end: date):
    return (FuelFillup.filled_on >= start) & (FuelFillup.filled_on < end)


def _totals(session: Session, start: date, end: date, tz: str) -> dict[str, Decimal]:
    """Mercado = notas de mercado. Combustível = notas de combustível + abastecimentos
    lançados por texto (os da foto já estão na nota; não conta duas vezes)."""
    in_period = receipts_between(start, end, tz)
    by_cat = dict(
        session.execute(
            select(Receipt.category, func.coalesce(func.sum(Receipt.total_amount), 0))
            .where(in_period).group_by(Receipt.category)
        ).all()
    )
    typed_fuel = session.scalar(
        select(func.coalesce(func.sum(FuelFillup.total), 0))
        .where(_fuel_between(start, end), FuelFillup.receipt_id.is_(None))
    )
    mercado = money(Decimal(by_cat.get(MERCADO, 0)))
    combustivel = money(Decimal(by_cat.get(COMBUSTIVEL, 0)) + Decimal(typed_fuel))
    return {"mercado": mercado, "combustivel": combustivel, "total": mercado + combustivel}


def spending_summary(session: Session, kind: str, ref: date, tz: str, top: int = 10) -> dict[str, Any]:
    """Resumo da semana (seg-dom) ou do mês que contém `ref`, com o período anterior pra comparar."""
    start, end = period_range(kind, ref)
    prev_start, _ = period_range(kind, start - timedelta(days=1))
    in_period = receipts_between(start, end, tz)

    item_value = ReceiptItem.total_price - func.coalesce(ReceiptItem.discount, 0)
    by_item_category = [
        {"category": cat or "Sem categoria", "total": money(Decimal(t))}
        for cat, t in session.execute(
            select(ReceiptItem.category, func.sum(item_value))
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(in_period, Receipt.category == MERCADO)
            .group_by(ReceiptItem.category)
            .order_by(func.sum(item_value).desc())
        )
    ]
    top_items = [
        {"key": key, "name": name, "total": money(Decimal(t)), "quantity": Decimal(q).normalize(),
         "unit": unit, "count": int(c)}
        for key, name, t, q, unit, c in session.execute(
            select(ReceiptItem.normalized_name, func.max(ReceiptItem.product_name), func.sum(item_value),
                   func.sum(ReceiptItem.quantity), func.max(ReceiptItem.unit), func.count(ReceiptItem.id))
            .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
            .where(in_period, Receipt.category == MERCADO)
            .group_by(ReceiptItem.normalized_name)
            .order_by(func.sum(item_value).desc())
            .limit(top)
        )
    ]
    fuel = session.execute(
        select(func.coalesce(func.sum(FuelFillup.liters), 0), func.count(FuelFillup.id))
        .where(_fuel_between(start, end))
    ).one()
    receipts_count = session.scalar(select(func.count(Receipt.id)).where(in_period))
    return {
        "period": kind,
        "start": start,
        "end": end - timedelta(days=1),  # último dia, inclusivo
        **_totals(session, start, end, tz),
        "previous": {"start": prev_start, **_totals(session, prev_start, start, tz)},
        "receipts_count": int(receipts_count or 0),
        "fuel_liters": Decimal(fuel[0]).normalize() if fuel[0] else Decimal(0),
        "fuel_fillups": int(fuel[1]),
        "by_item_category": by_item_category,
        "top_items": top_items,
    }


# ------------------------------------------------------------------ compras de um produto
@dataclass
class Purchase:
    day: date
    store: Optional[str]
    name: str
    key: str
    quantity: Decimal
    unit: Optional[str]
    unit_price: Optional[Decimal]
    total: Decimal

    def as_dict(self) -> dict[str, Any]:
        return {"date": self.day, "store": self.store, "name": self.name, "key": self.key,
                "quantity": self.quantity.normalize(), "unit": self.unit,
                "unit_price": self.unit_price, "total": self.total}


def _unit_price(quantity: Decimal, unit_price: Optional[Decimal], total: Decimal) -> Optional[Decimal]:
    if unit_price:
        return Decimal(unit_price).quantize(Decimal("0.01"))
    if quantity:
        return money(Decimal(total) / Decimal(quantity))
    return None


def purchases(session: Session, keys: Sequence[str], tz: str) -> list[Purchase]:
    """Todas as compras dos produtos (nomes normalizados), da mais antiga pra mais recente."""
    if not keys:
        return []
    zone = ZoneInfo(tz)
    rows = session.execute(
        select(ReceiptItem.product_name, ReceiptItem.normalized_name, ReceiptItem.quantity, ReceiptItem.unit,
               ReceiptItem.unit_price, ReceiptItem.total_price, Receipt.purchased_at, Store.name)
        .join(Receipt, ReceiptItem.receipt_id == Receipt.id)
        .outerjoin(Store, Receipt.store_id == Store.id)
        .where(ReceiptItem.normalized_name.in_(list(keys)))
        .order_by(Receipt.purchased_at)
    ).all()
    out = []
    for name, key, qty, unit, unit_price, total, when, store in rows:
        when = when if when.tzinfo else when.replace(tzinfo=zone)  # SQLite devolve sem fuso
        qty = Decimal(qty)
        out.append(Purchase(when.astimezone(zone).date(), store, name, key, qty, unit,
                            _unit_price(qty, unit_price, Decimal(total)), money(Decimal(total))))
    return out


def cheapest(items: Iterable[Purchase]) -> dict[str, Any]:
    """Vez mais barata (preço unitário), a última e o resumo por mercado.
    Só compara o que tem preço unitário; embalagens diferentes não são equivalentes."""
    priced = [p for p in items if p.unit_price is not None]
    if not priced:
        return {"cheapest": None, "last": None, "by_store": []}
    stores: dict[str, list[Decimal]] = {}
    for p in priced:
        stores.setdefault(p.store or "Mercado não identificado", []).append(p.unit_price)
    by_store = sorted(
        ({"store": s, "min": min(v), "avg": money(sum(v) / len(v)), "count": len(v)} for s, v in stores.items()),
        key=lambda r: r["min"],
    )
    best = min(priced, key=lambda p: (p.unit_price, p.day))
    return {"cheapest": best.as_dict(), "last": priced[-1].as_dict(), "by_store": by_store}


def duration(items: Sequence[Purchase], today: Optional[date] = None, min_purchases: int = 3) -> dict[str, Any]:
    """Quanto tempo dura uma unidade do produto.

    1. Junta as compras do mesmo dia (soma as quantidades).
    2. Para cada compra (menos a última): dias até a compra seguinte / quantidade comprada
       = quantos dias aquela compra durou por unidade.
    3. A estimativa é a MEDIANA desses valores (uma compra atípica não distorce).
    Precisa de pelo menos `min_purchases` dias de compra diferentes."""
    by_day: dict[date, Decimal] = {}
    unit = None
    for p in items:
        by_day[p.day] = by_day.get(p.day, Decimal(0)) + p.quantity
        unit = unit or p.unit
    days = sorted(by_day)
    base = {"purchases": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
            "unit": unit}
    if len(days) < min_purchases:
        return {**base, "status": "poucos_dados",
                "message": f"Preciso de pelo menos {min_purchases} compras em dias diferentes; achei {len(days)}."}
    per_unit, gaps = [], []
    for current, nxt in zip(days, days[1:]):
        gap = (nxt - current).days
        gaps.append(gap)
        per_unit.append(Decimal(gap) / by_day[current])
    days_per_unit = Decimal(statistics.median(per_unit)).quantize(Decimal("0.1"))
    days_between = Decimal(statistics.median(gaps)).quantize(Decimal("0.1"))
    next_purchase = days[-1] + timedelta(days=round(float(days_per_unit * by_day[days[-1]])))
    out = {**base, "status": "ok", "days_per_unit": days_per_unit, "days_between_purchases": days_between,
           "next_purchase": next_purchase}
    if today is not None:
        out["overdue"] = today > next_purchase
    return out


# ------------------------------------------------------------------ combustível
def fillup_dict(f: FuelFillup) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "date": f.filled_on,
        "liters": Decimal(f.liters).normalize(),
        "price_per_liter": Decimal(f.price_per_liter).quantize(Decimal("0.001")),
        "total": money(Decimal(f.total)),
        "station": station_name(f),
        "fuel_type": f.fuel_type,
        "source": f.source,
        "receipt_id": str(f.receipt_id) if f.receipt_id else None,
    }


def station_name(f: FuelFillup) -> str:
    if f.store is not None:
        return f.store.name
    return f.station_name or "Posto não informado"


def fuel_summary(session: Session, since: Optional[date] = None) -> dict[str, Any]:
    """Preço do litro ao longo do tempo e o posto mais barato (média e mínimo)."""
    q = select(FuelFillup).order_by(FuelFillup.filled_on, FuelFillup.created_at)
    if since is not None:
        q = q.where(FuelFillup.filled_on >= since)
    fills = list(session.scalars(q))
    rows = [fillup_dict(f) for f in fills]
    stations: dict[str, list[dict]] = {}
    for r in rows:
        stations.setdefault(r["station"], []).append(r)
    by_station = sorted(
        (
            {
                "station": name,
                "count": len(rs),
                "avg_price": (sum(r["price_per_liter"] for r in rs) / len(rs)).quantize(Decimal("0.001")),
                "min_price": min(r["price_per_liter"] for r in rs),
                "last_date": rs[-1]["date"],
            }
            for name, rs in stations.items()
        ),
        key=lambda s: (s["avg_price"], -s["count"]),
    )
    liters = sum((r["liters"] for r in rows), Decimal(0))
    total = sum((r["total"] for r in rows), ZERO)
    return {
        "fillups": rows,
        "price_series": [{"date": r["date"], "price_per_liter": r["price_per_liter"], "station": r["station"]}
                         for r in rows],
        "stations": by_station,
        "cheapest_station": by_station[0] if by_station else None,
        "liters": liters.normalize() if rows else Decimal(0),
        "total": total,
        "avg_price": (total / liters).quantize(Decimal("0.001")) if liters else None,
    }


def local_today(tz: str) -> date:
    from datetime import datetime

    return datetime.now(ZoneInfo(tz)).date()

