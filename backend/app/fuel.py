"""Abastecimentos: mensagem rápida no bot ou foto do cupom do posto.

Mensagem (parser determinístico, sem IA):
    abasteci 40L a 6,19                -> 40 L, R$ 6,19/L, total R$ 247,60, hoje
    abasteci 40l a 6,19 no Shell Centro -> idem, posto "Shell Centro"
    abasteci 250 a 6,19                -> total R$ 250 (número sem L = reais), 40,388 L
    abasteci 40L 247,60 ontem          -> preço calculado (247,60 / 40), data de ontem
    abasteci 35L etanol a 4,09 03/12   -> tipo etanol, data 03/12

Regra para o número que acompanha os litros: abaixo de R$ 20 é preço por litro;
a partir de R$ 20 é o total pago (nenhum combustível custa R$ 20 o litro).

Foto: o item de combustível da nota (GASOLINA, ETANOL, DIESEL...) vira o abastecimento,
com litros = quantidade e preço = preço unitário da nota.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from app.models import FuelFillup, Receipt, ReceiptItem
from app.repository import strip_accents

PRICE_LIMIT = Decimal("20")  # abaixo disso o número é preço por litro
TOLERANCE = Decimal("0.05")
L3 = Decimal("0.001")
C2 = Decimal("0.01")

FUEL_TYPES = {"gasolina": "gasolina", "etanol": "etanol", "alcool": "etanol", "diesel": "diesel", "gnv": "gnv"}
_FUEL_ITEM = re.compile(r"\b(GASOLINA|ETANOL|ALCOOL|DIESEL|GNV|S10|S500)\b")

_TRIGGER = re.compile(r"^\s*abast(?:eci|ecimento|ecido)\b", re.IGNORECASE)
_NUMBER = r"\d+(?:[.,]\d+)?"
_LITERS = re.compile(rf"({_NUMBER})\s*(?:l|lt|lts|litro|litros)\b")
_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_STATION = re.compile(r"\b(?:no|na|posto)\s+(.+)$", re.IGNORECASE)


@dataclass
class FuelInput:
    filled_on: date
    liters: Decimal
    price_per_liter: Decimal
    total: Decimal
    station_name: Optional[str] = None
    fuel_type: Optional[str] = None


def _dec(text: str) -> Decimal:
    return Decimal(text.replace(",", "."))


def looks_like_fuel(text: str) -> bool:
    return bool(_TRIGGER.match(text or ""))


def complete(liters: Optional[Decimal], price: Optional[Decimal], total: Optional[Decimal]
             ) -> Optional[tuple[Decimal, Decimal, Decimal]]:
    """Com dois dos três valores, calcula o terceiro. Devolve (litros, preço/L, total)."""
    if liters and price:
        total = (liters * price).quantize(C2, ROUND_HALF_UP)
    elif total and price:
        liters = (total / price).quantize(L3, ROUND_HALF_UP)
    elif liters and total:
        price = (total / liters).quantize(L3, ROUND_HALF_UP)
    else:
        return None
    if liters <= 0 or price <= 0 or total <= 0:
        return None
    return liters.quantize(L3), price.quantize(L3), total.quantize(C2)


def parse_fuel_text(text: str, today: date) -> Optional[FuelInput]:
    """Lê "abasteci ..." e devolve o abastecimento, ou None se faltar informação."""
    if not looks_like_fuel(text):
        return None
    body = _TRIGGER.sub("", text, count=1).strip()

    # posto: "no Shell Centro" / "na Ipiranga" / "posto Ale" — sempre no fim
    station = None
    m = _STATION.search(body)
    if m:
        station = " ".join(m.group(1).split()).strip(" .") or None
        body = body[: m.start()]
    plain = strip_accents(body).lower()

    filled_on = today
    if re.search(r"\banteontem\b", plain):
        filled_on = today - timedelta(days=2)
    elif re.search(r"\bontem\b", plain):
        filled_on = today - timedelta(days=1)
    d = _DATE.search(plain)
    if d:
        day, month = int(d.group(1)), int(d.group(2))
        year = int(d.group(3)) if d.group(3) else today.year
        year = year + 2000 if year < 100 else year
        try:
            filled_on = date(year, month, day)
        except ValueError:
            return None
        if filled_on > today and not d.group(3):  # "28/12" lido em janeiro = ano passado
            filled_on = date(year - 1, month, day)
        plain = plain[: d.start()] + " " + plain[d.end():]

    fuel_type = next((v for k, v in FUEL_TYPES.items() if re.search(rf"\b{k}\b", plain)), None)

    liters = None
    lm = _LITERS.search(plain)
    if lm:
        liters = _dec(lm.group(1))
        plain = plain[: lm.start()] + " " + plain[lm.end():]
    numbers = [_dec(n) for n in re.findall(_NUMBER, plain)]

    price = total = None
    if liters is not None and numbers:
        if numbers[0] < PRICE_LIMIT:
            price = numbers[0]
        else:
            total = numbers[0]
    elif liters is None and len(numbers) >= 2:
        a, b = numbers[0], numbers[1]
        total, price = (a, b) if b < PRICE_LIMIT <= a else (b, a) if a < PRICE_LIMIT <= b else (None, None)
    values = complete(liters, price, total)
    if values is None:
        return None
    liters, price, total = values
    return FuelInput(filled_on, liters, price, total, station, fuel_type)


def create_from_text(session, data: FuelInput) -> FuelFillup:
    fill = FuelFillup(
        filled_on=data.filled_on, liters=data.liters, price_per_liter=data.price_per_liter, total=data.total,
        station_name=data.station_name, fuel_type=data.fuel_type, source="texto",
    )
    session.add(fill)
    session.flush()
    return fill


def delete_typed(session, fillup_id) -> bool:
    """Desfaz um abastecimento lançado por texto (os da foto saem junto com a nota)."""
    import uuid

    try:
        fid = uuid.UUID(str(fillup_id))
    except ValueError:
        return False
    fill = session.get(FuelFillup, fid)
    if fill is None or fill.source != "texto":
        return False
    session.delete(fill)
    session.flush()
    return True


# ------------------------------------------------------------------ foto do cupom
def fuel_item(items: list[ReceiptItem]) -> Optional[ReceiptItem]:
    """O item de combustível da nota (o de maior valor, se houver mais de um)."""
    found = [i for i in items if _FUEL_ITEM.search(strip_accents(i.product_name or "").upper())]
    return max(found, key=lambda i: Decimal(i.total_price)) if found else None


def _fuel_type(description: str) -> Optional[str]:
    text = strip_accents(description).lower()
    if "diesel" in text or re.search(r"\bs(10|500)\b", text):
        return "diesel"
    return next((v for k, v in FUEL_TYPES.items() if k in text), None)


def attach_fillup(session, receipt: Receipt) -> Optional[FuelFillup]:
    """Se a nota tem item de combustível: marca a nota como Combustível e cria o abastecimento."""
    item = fuel_item(list(receipt.items))
    if item is None:
        return None
    # litros e total são o que a bomba mediu e o que foi pago; o preço impresso vale se fechar a conta
    values = complete(Decimal(item.quantity), None, Decimal(item.total_price))
    if values is None:
        return None
    liters, price, total = values
    if item.unit_price and abs(total - liters * Decimal(item.unit_price)) <= TOLERANCE:
        price = Decimal(item.unit_price).quantize(L3)
    tz = ZoneInfo(os.environ.get("APP_TIMEZONE", "America/Sao_Paulo"))
    when = receipt.purchased_at if receipt.purchased_at.tzinfo else receipt.purchased_at.replace(tzinfo=tz)
    receipt.category = "Combustível"
    fill = FuelFillup(
        filled_on=when.astimezone(tz).date(), liters=liters, price_per_liter=price, total=total,
        store=receipt.store, receipt_id=receipt.id, fuel_type=_fuel_type(item.product_name), source="foto",
    )
    session.add(fill)
    session.flush()
    return fill
