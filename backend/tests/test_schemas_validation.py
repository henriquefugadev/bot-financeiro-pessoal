from datetime import datetime
from decimal import Decimal

import pytest

from app.schemas import (
    ReceiptExtraction,
    access_key_is_valid,
    cnpj_is_valid,
    parse_datetime,
    to_decimal,
)
from app.services.validation import check_lines, validate_extraction


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("18,48", "18.48"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("R$ 64,45", "64.45"),
        (12.49, "12.49"),
        (3, "3"),
        ("0,448", "0.448"),
    ],
)
def test_to_decimal(raw, expected):
    assert to_decimal(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, "", "abc", True])
def test_to_decimal_invalid(raw):
    assert to_decimal(raw) is None


@pytest.mark.parametrize(
    "raw",
    ["2026-09-02T16:07:24", "02/09/2026 16:07:24", "02:09:2026 16:07:24", "2026-09-02 16:07:24"],
)
def test_parse_datetime_formats(raw):
    assert parse_datetime(raw) == datetime(2026, 9, 2, 16, 7, 24)


def test_cnpj_and_access_key_check_digits():
    assert cnpj_is_valid("11222333000181")
    assert not cnpj_is_valid("11222333000182")
    assert not cnpj_is_valid("11111111111111")
    assert access_key_is_valid("52260911222333000181650050000909571001615821")
    assert not access_key_is_valid("52260911222333000181650050000909571001615822")


def test_extraction_normalizes_fields(nota2):
    ex = ReceiptExtraction.model_validate(nota2)
    assert ex.cnpj == "11222333000181"
    assert ex.access_key == "52260911222333000181650050000909571001615821"
    assert ex.purchased_at == datetime(2026, 9, 2, 16, 7, 24)
    assert ex.total_amount == Decimal("64.45")
    assert ex.items[1].quantity == Decimal("0.448")
    assert ex.discount_total == Decimal("0")


def test_cnpj_comes_from_access_key_when_unreadable(extraction1):
    # na nota1 o topo (com o CNPJ) saiu cortado, mas a chave de acesso tem o CNPJ dentro
    assert extraction1.cnpj == "11222333000181"


def test_misread_access_key_is_dropped(nota2):
    nota2["access_key"] = "5226 0958 0665 1400 0391 6500 5000 0909 5710 0161 5820"
    assert ReceiptExtraction.model_validate(nota2).access_key is None


def test_item_without_price_is_dropped_with_warning(nota2):
    nota2["items"][0]["total_price"] = None
    ex = ReceiptExtraction.model_validate(nota2)
    assert len(ex.items) == 7
    assert any("ignorados" in w for w in ex.warnings)


def test_real_receipts_pass_validation(nota1, nota2):
    for data, total in ((nota1, "125.26"), (nota2, "64.45")):
        result = validate_extraction(ReceiptExtraction.model_validate(data))
        assert result.ok, result
        assert result.items_sum == Decimal(total)
        assert result.line_issues == []


def test_sum_mismatch_detected(nota2):
    nota2["items"].pop()  # IA "esqueceu" um item de 12,99
    result = validate_extraction(ReceiptExtraction.model_validate(nota2))
    assert not result.ok
    assert result.reason == "sum_mismatch"
    assert result.difference == Decimal("12.99")


def test_tolerance_boundary(nota2):
    nota2["total_amount"] = 64.50
    assert validate_extraction(ReceiptExtraction.model_validate(nota2)).ok
    nota2["total_amount"] = 64.51
    assert not validate_extraction(ReceiptExtraction.model_validate(nota2)).ok


def test_missing_total_and_no_items(nota2):
    nota2["total_amount"] = None
    assert validate_extraction(ReceiptExtraction.model_validate(nota2)).reason == "no_total"
    nota2["items"] = []
    assert validate_extraction(ReceiptExtraction.model_validate(nota2)).reason == "no_items"


def test_discounts_not_double_counted(nota2):
    nota2["items"][6]["discount"] = 2.00
    nota2["discount_total"] = 2.00  # rodapé repete o desconto do item
    nota2["total_amount"] = 62.45
    assert validate_extraction(ReceiptExtraction.model_validate(nota2)).ok


def test_line_check_flags_wrong_line(nota2):
    nota2["items"][1]["total_price"] = 8.52  # 0,448 x 12,99 = 5,82
    issues = check_lines(ReceiptExtraction.model_validate(nota2))
    assert len(issues) == 1 and "item 2" in issues[0]
