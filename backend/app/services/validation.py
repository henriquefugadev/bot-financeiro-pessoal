"""Validação por soma (regra do CLAUDE.md): soma dos itens x total da nota."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from app.schemas import ReceiptExtraction

CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class ValidationResult:
    ok: bool
    reason: Optional[str]  # None | "no_items" | "no_total" | "sum_mismatch"
    items_sum: Decimal  # soma das linhas já descontando descontos
    total_amount: Optional[Decimal]
    difference: Optional[Decimal]
    line_issues: list[str] = field(default_factory=list)


def total_discount(extraction: ReceiptExtraction, tolerance: Decimal = Decimal("0.05")) -> Decimal:
    item_discounts = sum((i.discount for i in extraction.items), Decimal("0"))
    footer = extraction.discount_total
    if item_discounts and footer and abs(item_discounts - footer) <= tolerance:
        # o rodapé só está repetindo a soma dos descontos dos itens
        return footer
    return item_discounts + footer


def check_lines(extraction: ReceiptExtraction) -> list[str]:
    """Confere quantidade x preço unitário de cada linha (só alerta, não bloqueia)."""
    issues = []
    for idx, item in enumerate(extraction.items, start=1):
        if item.unit_price is None:
            continue
        expected = money(item.quantity * item.unit_price)
        line_tolerance = max(Decimal("0.02"), money(item.total_price * Decimal("0.01")))
        if abs(expected - item.total_price) > line_tolerance:
            n = item.line_number or idx
            issues.append(
                f"item {n}: {item.quantity} × {item.unit_price} = {expected}, mas a nota diz {item.total_price}"
            )
    return issues


def validate_extraction(extraction: ReceiptExtraction, tolerance: Decimal = Decimal("0.05")) -> ValidationResult:
    gross = sum((i.total_price for i in extraction.items), Decimal("0"))
    items_sum = money(gross - total_discount(extraction, tolerance))
    total = money(extraction.total_amount) if extraction.total_amount is not None else None
    lines = check_lines(extraction)

    if not extraction.items:
        return ValidationResult(False, "no_items", items_sum, total, None, lines)
    if total is None:
        return ValidationResult(False, "no_total", items_sum, None, None, lines)

    difference = money(abs(items_sum - total))
    if difference > tolerance:
        return ValidationResult(False, "sum_mismatch", items_sum, total, difference, lines)
    return ValidationResult(True, None, items_sum, total, difference, lines)
