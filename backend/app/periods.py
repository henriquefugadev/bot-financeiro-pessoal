"""Períodos (mês e semana) no fuso do app.

Mês é sempre representado pelo 1º dia (date) e semana pela segunda-feira.
Os limites viram datetimes com fuso para filtrar `receipts.purchased_at`.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional

from app.models import Receipt
from app.repository import month_bounds


def month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def shift_month(month: date, delta: int) -> date:
    idx = month.year * 12 + month.month - 1 + delta
    return date(idx // 12, idx % 12 + 1, 1)


def week_start(d: date) -> date:
    """Segunda-feira da semana de `d`."""
    return d - timedelta(days=d.weekday())


def parse_month(raw: Optional[str], today: Optional[date] = None) -> date:
    if not raw:
        return month_start(today or date.today())
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", raw.strip())
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError(f"mês inválido: {raw!r} (use AAAA-MM)")
    return date(int(m.group(1)), int(m.group(2)), 1)


def period_range(kind: str, ref: date) -> tuple[date, date]:
    """(início, fim exclusivo) do período que contém `ref`. kind: semana | mes."""
    if kind == "semana":
        start = week_start(ref)
        return start, start + timedelta(days=7)
    if kind == "mes":
        start = month_start(ref)
        return start, shift_month(start, 1)
    raise ValueError(f"período inválido: {kind!r} (use semana ou mes)")


def day_bounds(start: date, end: date, tz: str) -> tuple[datetime, datetime]:
    """Datas locais [start, end) -> datetimes com fuso."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(tz)
    return (datetime(start.year, start.month, start.day, tzinfo=zone),
            datetime(end.year, end.month, end.day, tzinfo=zone))


def receipts_in(month: date, tz: str):
    """Filtro SQLAlchemy: notas compradas no mês (no fuso do app)."""
    start, end = month_bounds(month.year, month.month, tz)
    return (Receipt.purchased_at >= start) & (Receipt.purchased_at < end)


def receipts_between(start: date, end: date, tz: str):
    lo, hi = day_bounds(start, end, tz)
    return (Receipt.purchased_at >= lo) & (Receipt.purchased_at < hi)
