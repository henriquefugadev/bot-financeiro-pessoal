from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app import spending
from app.db import session_scope
from app.models import Receipt, ReceiptItem, Store

TZ = "America/Sao_Paulo"
SP = ZoneInfo(TZ)
OCT = date(2026, 10, 1)
TODAY = date(2026, 10, 25)


def store(session, name):
    s = session.query(Store).filter_by(name=name).one_or_none()
    if s is None:
        s = Store(name=name, normalized_name=name.upper())
        session.add(s)
        session.flush()
    return s


def receipt(session, store_name, when, items, category="Mercado"):
    """items: (nome, qtd, unidade, preço unitário ou None, total)"""
    r = Receipt(store=store(session, store_name), purchased_at=when, category=category,
                total_amount=sum(Decimal(i[4]) for i in items))
    for n, (name, q, unit, up, total) in enumerate(items, start=1):
        r.items.append(ReceiptItem(line_number=n, product_name=name, normalized_name=name.upper(),
                                   quantity=Decimal(q), unit=unit, unit_price=Decimal(up) if up else None,
                                   total_price=Decimal(total)))
    session.add(r)
    session.flush()
    return r


def seed(session):
    receipt(session, "Mercado A", datetime(2026, 10, 2, 10, tzinfo=SP),
            [("Ovos brancos 12un", "1", "Dz", "19.90", "19.90"), ("Leite integral", "2", "Un", "5.00", "10.00")])
    receipt(session, "Mercado B", datetime(2026, 10, 9, 10, tzinfo=SP),
            [("Ovos brancos 12un", "2", "Dz", None, "46.00")])
    receipt(session, "Mercado A", datetime(2026, 9, 15, 10, tzinfo=SP),
            [("Ovos brancos 12un", "2", "Dz", "21.00", "42.00")])
    receipt(session, "Drogaria", datetime(2026, 10, 3, 10, tzinfo=SP),
            [("Dipirona", "1", "Un", "8.00", "8.00")], category="Farmácia")


def test_stores_in_month(sessions):
    with session_scope(sessions) as s:
        seed(s)
        got = spending.stores_in_month(s, OCT, TZ, category="Mercado")
    assert [(g["store"], g["total"], g["count"]) for g in got] == [
        ("Mercado B", Decimal("46.00"), 1),
        ("Mercado A", Decimal("29.90"), 1),
    ]


def test_products_in_month_with_search(sessions):
    with session_scope(sessions) as s:
        seed(s)
        all_ = spending.products_in_month(s, OCT, TZ, category="Mercado")
        eggs = spending.products_in_month(s, OCT, TZ, q="ovo")
    assert [p["name"] for p in all_] == ["Ovos brancos 12un", "Leite integral"]
    assert all_[0]["total"] == Decimal("65.90")
    assert all_[0]["quantity"] == Decimal("3")
    assert all_[0]["key"] == "OVOS BRANCOS 12UN"
    assert [p["name"] for p in eggs] == ["Ovos brancos 12un"]


def test_product_history(sessions):
    with session_scope(sessions) as s:
        seed(s)
        h = spending.product_history(s, "OVOS BRANCOS 12UN", TZ, today=TODAY)
    assert h["name"] == "Ovos brancos 12un"
    assert h["this_month"] == {"total": Decimal("65.90"), "quantity": Decimal("3")}
    assert h["last_month"] == {"total": Decimal("42.00"), "quantity": Decimal("2")}
    assert [(p["store"], p["unit_price"]) for p in h["purchases"]] == [
        ("Mercado B", Decimal("23.00")),  # sem preço unitário: total / quantidade
        ("Mercado A", Decimal("19.90")),
        ("Mercado A", Decimal("21.00")),
    ]
    assert h["cheapest"]["store"] == "Mercado A"
    assert h["cheapest"]["unit_price"] == Decimal("19.90")


def test_product_history_unknown(sessions):
    with session_scope(sessions) as s:
        h = spending.product_history(s, "NADA", TZ, today=TODAY)
    assert h["purchases"] == [] and h["cheapest"] is None
