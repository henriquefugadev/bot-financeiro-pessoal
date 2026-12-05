"""Métricas de consumo: duração, mais barato, resumo da semana/mês com combustível."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import consumo, fuel, repository
from app.consumo import Purchase
from app.db import session_scope
from app.schemas import ReceiptExtraction

TZ = "America/Sao_Paulo"


def p(day, qty="1", price="18.90", store="Mercado A", key="OVO BCO EXT C 30"):
    q = Decimal(qty)
    return Purchase(day, store, key, key, q, "UN", Decimal(price), (q * Decimal(price)).quantize(Decimal("0.01")))


# ------------------------------------------------------------------ duração
def test_duration_uses_median_days_per_unit():
    # 1 cartela dura 10 dias, 2 cartelas duram 20; a compra atípica (1 em 40 dias) não distorce
    items = [p(date(2026, 9, 1)), p(date(2026, 9, 11), "2"), p(date(2026, 10, 1)), p(date(2026, 11, 10)),
             p(date(2026, 11, 20))]
    d = consumo.duration(items, today=date(2026, 12, 5))
    assert d["status"] == "ok"
    assert d["days_per_unit"] == Decimal("10.0")
    assert d["days_between_purchases"] == Decimal("15.0")
    assert d["next_purchase"] == date(2026, 11, 30) and d["overdue"] is True
    assert d["purchases"] == 5 and d["first"] == date(2026, 9, 1)


def test_duration_merges_same_day_and_needs_three_days():
    same_day = [p(date(2026, 9, 1)), p(date(2026, 9, 1)), p(date(2026, 9, 21))]
    d = consumo.duration(same_day)
    assert d["status"] == "poucos_dados" and d["purchases"] == 2
    assert consumo.duration([])["status"] == "poucos_dados"
    three = same_day + [p(date(2026, 10, 11))]
    d = consumo.duration(three)
    assert d["status"] == "ok"
    assert d["days_per_unit"] == Decimal("15.0")  # 20 dias / 2 cartelas e 20 dias / 1 -> mediana 15


# ------------------------------------------------------------------ mais barato
def test_cheapest_and_by_store():
    items = [p(date(2026, 9, 1), price="18.90", store="A"), p(date(2026, 9, 10), price="16.50", store="B"),
             p(date(2026, 9, 20), price="17.00", store="A")]
    c = consumo.cheapest(items)
    assert c["cheapest"]["store"] == "B" and c["cheapest"]["unit_price"] == Decimal("16.50")
    assert c["last"]["date"] == date(2026, 9, 20)
    assert [s["store"] for s in c["by_store"]] == ["B", "A"]
    assert c["by_store"][1] == {"store": "A", "min": Decimal("17.00"), "avg": Decimal("17.95"), "count": 2}
    assert consumo.cheapest([]) == {"cheapest": None, "last": None, "by_store": []}


def test_categories():
    assert consumo.normalize_receipt_category("combustivel") == "Combustível"
    assert consumo.normalize_receipt_category(" MERCADO ") == "Mercado"
    with pytest.raises(ValueError):
        consumo.normalize_receipt_category("Farmácia")
    assert consumo.normalize_item_category("laticinios") == "Laticínios"
    assert consumo.normalize_item_category("Brinquedos") == "Outros"
    assert consumo.normalize_item_category("") is None


# ------------------------------------------------------------------ com banco
def _save(s, data, when):
    ex = ReceiptExtraction.model_validate(data)
    total = sum(Decimal(str(i["total_price"])) for i in data["items"])
    return repository.save_receipt(s, ex, purchased_at=when, items_sum=total, total_amount=total,
                                   confirmation_mode="auto", image_path=None, chat_id=None, model="t", raw=None)


def _nota(store, items, access=None):
    return {"store_name": store, "items": [
        {"description": d, "quantity": q, "unit": "UN", "unit_price": pr, "total_price": round(q * pr, 2),
         "category": c} for d, q, pr, c in items]}


def test_purchases_and_summary(sessions):
    with session_scope(sessions) as s:
        _save(s, _nota("MERCADO A", [("OVO BCO EXT C/30", 1, 18.90, "Carnes e ovos"),
                                     ("LEITE INTEGRAL 1L", 6, 4.99, "Laticínios")]),
              datetime(2026, 11, 30, 15, tzinfo=timezone.utc))  # segunda
        _save(s, _nota("MERCADO B", [("OVO BCO EXT C/30", 2, 16.50, "Carnes e ovos")]),
              datetime(2026, 12, 3, 15, tzinfo=timezone.utc))
        fuel.create_from_text(s, fuel.parse_fuel_text("abasteci 40L a 6,19", date(2026, 12, 4)))

    with session_scope(sessions) as s:
        items = consumo.purchases(s, ["OVO BCO EXT C 30"], TZ)
        assert [(i.day, i.store, i.quantity) for i in items] == [
            (date(2026, 11, 30), "MERCADO A", Decimal("1")), (date(2026, 12, 3), "MERCADO B", Decimal("2"))]

        week = consumo.spending_summary(s, "semana", date(2026, 12, 5), TZ)
        assert (week["start"], week["end"]) == (date(2026, 11, 30), date(2026, 12, 6))
        assert week["mercado"] == Decimal("81.84") and week["combustivel"] == Decimal("247.60")
        assert week["total"] == Decimal("329.44") and week["fuel_fillups"] == 1
        assert week["by_item_category"][0] == {"category": "Carnes e ovos", "total": Decimal("51.90")}
        assert week["top_items"][0]["key"] == "OVO BCO EXT C 30"

        month = consumo.spending_summary(s, "mes", date(2026, 12, 5), TZ)
        assert month["mercado"] == Decimal("33.00")  # a nota de 30/11 fica em novembro
        assert month["previous"]["mercado"] == Decimal("48.84")

        f = consumo.fuel_summary(s)
        assert f["cheapest_station"]["station"] == "Posto não informado"
        assert f["avg_price"] == Decimal("6.190") and f["liters"] == Decimal("40")
