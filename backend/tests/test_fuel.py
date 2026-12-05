"""Combustível: parser da mensagem "abasteci ..." e abastecimento a partir do cupom do posto."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app import fuel, repository
from app.db import session_scope
from app.models import FuelFillup, Receipt
from app.schemas import ReceiptExtraction

TODAY = date(2026, 12, 5)  # sábado


@pytest.mark.parametrize(
    "text, expected",
    [
        ("abasteci 40L a 6,19", (date(2026, 12, 5), "40.000", "6.190", "247.60", None, None)),
        ("Abasteci 40 litros a R$ 6,19", (date(2026, 12, 5), "40.000", "6.190", "247.60", None, None)),
        ("abasteci 40l a 6,19 no Shell Centro", (date(2026, 12, 5), "40.000", "6.190", "247.60", "Shell Centro", None)),
        ("abasteci 250 a 6,19", (date(2026, 12, 5), "40.388", "6.190", "250.00", None, None)),
        ("abasteci R$ 250 a 6,19 na Ipiranga", (date(2026, 12, 5), "40.388", "6.190", "250.00", "Ipiranga", None)),
        ("abasteci 6,19 250", (date(2026, 12, 5), "40.388", "6.190", "250.00", None, None)),
        ("abasteci 40L 247,60 ontem", (date(2026, 12, 4), "40.000", "6.190", "247.60", None, None)),
        ("abasteci 35,5L etanol a 4,09 03/12", (date(2026, 12, 3), "35.500", "4.090", "145.20", None, "etanol")),
        ("abasteci 30L gasolina a 6,29 anteontem posto Ale", (date(2026, 12, 3), "30.000", "6.290", "188.70", "Ale", "gasolina")),
        ("abasteci 40L a 6,19 28/12", (date(2025, 12, 28), "40.000", "6.190", "247.60", None, None)),
    ],
)
def test_parse_fuel_text(text, expected):
    got = fuel.parse_fuel_text(text, TODAY)
    assert got is not None
    assert (got.filled_on, str(got.liters), str(got.price_per_liter), str(got.total),
            got.station_name, got.fuel_type) == tuple(expected)
    assert abs(got.total - got.liters * got.price_per_liter) <= Decimal("0.05")


@pytest.mark.parametrize("text", ["abasteci", "abasteci 40L", "abasteci muito hoje", "comprei 40L a 6,19",
                                  "abasteci 40L a 6,19 31/02"])
def test_parse_fuel_text_rejects(text):
    assert fuel.parse_fuel_text(text, TODAY) is None


def test_create_and_undo_typed_fillup(sessions):
    data = fuel.parse_fuel_text("abasteci 40L a 6,19 no Shell", TODAY)
    with session_scope(sessions) as s:
        fid = fuel.create_from_text(s, data).id
    with session_scope(sessions) as s:
        assert fuel.delete_typed(s, fid) is True
        assert fuel.delete_typed(s, fid) is False
        assert fuel.delete_typed(s, "não-é-uuid") is False


POSTO = {
    "store_name": "AUTO POSTO EXEMPLO",
    "cnpj": None,
    "purchased_at": "2026-12-02T08:15:00",
    "items": [
        {"line_number": 1, "description": "GASOLINA COMUM", "quantity": 40.0, "unit": "L",
         "unit_price": 6.19, "total_price": 247.60, "category": "Combustível"},
        {"line_number": 2, "description": "AGUA MINERAL 500ML", "quantity": 1, "unit": "UN",
         "unit_price": 3.50, "total_price": 3.50, "category": "Bebidas"},
    ],
    "total_amount": 251.10,
}


def _save(s, data):
    ex = ReceiptExtraction.model_validate(data)
    return repository.save_receipt(
        s, ex, purchased_at=datetime(2026, 12, 2, 11, 15, tzinfo=timezone.utc), items_sum=Decimal("251.10"),
        total_amount=Decimal("251.10"), confirmation_mode="auto", image_path=None, chat_id=None, model="t", raw=None,
    )


def test_fuel_receipt_becomes_fillup(sessions):
    with session_scope(sessions) as s:
        receipt = _save(s, POSTO)
        rid = receipt.id
    with session_scope(sessions) as s:
        r = s.get(Receipt, rid)
        assert r.category == "Combustível"
        assert [i.category for i in r.items] == ["Combustível", "Bebidas"]
        f = s.query(FuelFillup).one()
        assert (f.filled_on, f.liters, f.price_per_liter, f.total, f.source, f.fuel_type) == (
            date(2026, 12, 2), Decimal("40.000"), Decimal("6.190"), Decimal("247.60"), "foto", "gasolina")
        assert f.store_id == r.store_id and f.receipt_id == rid
    # foto não se desfaz pelo botão do texto: sai junto com a nota
    with session_scope(sessions) as s:
        assert fuel.delete_typed(s, f.id) is False


def test_market_receipt_has_no_fillup(sessions, nota1):
    with session_scope(sessions) as s:
        r = _save(s, nota1)
        assert r.category == "Mercado"
        assert s.query(FuelFillup).count() == 0


def test_rounded_pump_price_is_recomputed(sessions):
    data = {**POSTO, "items": [{"description": "ETANOL HIDRATADO", "quantity": 32.258, "unit": "L",
                                "unit_price": 4.1, "total_price": 129.99}], "total_amount": 129.99}
    with session_scope(sessions) as s:
        _save(s, data)
        f = s.query(FuelFillup).one()
        assert f.total == Decimal("129.99") and f.fuel_type == "etanol"
        assert abs(f.total - f.liters * f.price_per_liter) <= Decimal("0.05")
