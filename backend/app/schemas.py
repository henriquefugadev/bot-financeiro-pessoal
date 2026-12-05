"""Modelo dos dados extraídos de uma nota fiscal (NFC-e / cupom).

Tudo que vem da IA passa por aqui antes de ser usado: números viram Decimal,
CNPJ e chave de acesso ficam só com dígitos, datas em vários formatos são
aceitas. Campo ilegível vira None em vez de quebrar.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

_DIGITS = re.compile(r"\D+")


def to_decimal(value: Any) -> Optional[Decimal]:
    """Converte 1.234,56 / 1234.56 / 18,48 / 18.48 / 18 para Decimal."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip().replace("R$", "").replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:
        # o separador que aparece por último é o decimal
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def only_digits(value: Any) -> str:
    return _DIGITS.sub("", str(value or ""))


def access_key_is_valid(key: str) -> bool:
    """Chave de acesso NF-e/NFC-e: 44 dígitos, o último é dígito verificador módulo 11."""
    if len(key) != 44 or not key.isdigit():
        return False
    weights = (2, 3, 4, 5, 6, 7, 8, 9)
    total = sum(int(d) * weights[i % 8] for i, d in enumerate(reversed(key[:43])))
    rest = total % 11
    return int(key[43]) == (0 if rest < 2 else 11 - rest)


_CNPJ_CHARS = re.compile(r"[^0-9A-Z]+")


def normalize_cnpj(value: Any) -> str:
    """Mantém dígitos e letras (CNPJ alfanumérico existe desde jul/2026)."""
    return _CNPJ_CHARS.sub("", str(value or "").upper())


def cnpj_is_valid(cnpj: str) -> bool:
    if len(cnpj) != 14 or not cnpj[12:].isdigit() or len(set(cnpj)) == 1:
        return False

    def digit(base: str) -> int:
        weights = list(range(len(base) - 7, 1, -1)) + list(range(9, 1, -1))
        rest = sum((ord(c) - 48) * w for c, w in zip(base, weights)) % 11
        return 0 if rest < 2 else 11 - rest

    first = digit(cnpj[:12])
    return first == int(cnpj[12]) and digit(cnpj[:12] + str(first)) == int(cnpj[13])


_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d/%m/%y %H:%M:%S",
    "%d/%m/%y %H:%M",
    "%d/%m/%y",
    "%d:%m:%Y %H:%M:%S",  # formato "Emis:01:09:2026 20:09:47" de alguns PDVs
)


def parse_datetime(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


class ExtractedItem(BaseModel):
    line_number: Optional[int] = None
    code: Optional[str] = None
    description: str
    quantity: Decimal = Decimal("1")
    unit: Optional[str] = None
    unit_price: Optional[Decimal] = None
    total_price: Decimal
    discount: Decimal = Decimal("0")
    category: Optional[str] = None  # Hortifruti, Laticínios... (consumo.ITEM_CATEGORIES)

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, v: Any) -> str:
        text = " ".join(str(v or "").split())
        return text or "ITEM SEM DESCRIÇÃO"

    @field_validator("code", "unit", "category", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Optional[str]:
        text = str(v).strip() if v is not None else ""
        return text or None

    @field_validator("quantity", mode="before")
    @classmethod
    def _quantity(cls, v: Any) -> Decimal:
        d = to_decimal(v)
        return d if d is not None and d > 0 else Decimal("1")

    @field_validator("unit_price", mode="before")
    @classmethod
    def _unit_price(cls, v: Any) -> Optional[Decimal]:
        return to_decimal(v)

    @field_validator("total_price", mode="before")
    @classmethod
    def _total_price(cls, v: Any) -> Decimal:
        d = to_decimal(v)
        if d is None:
            raise ValueError("total_price ilegível")
        return d

    @field_validator("discount", mode="before")
    @classmethod
    def _discount(cls, v: Any) -> Decimal:
        d = to_decimal(v)
        return abs(d) if d is not None else Decimal("0")


class ReceiptExtraction(BaseModel):
    store_name: Optional[str] = None
    legal_name: Optional[str] = None
    cnpj: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    purchased_at: Optional[datetime] = None
    access_key: Optional[str] = None
    nfce_number: Optional[str] = None
    items: list[ExtractedItem] = Field(default_factory=list)
    discount_total: Decimal = Decimal("0")
    total_amount: Optional[Decimal] = None
    payment_method: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)

    @field_validator("store_name", "legal_name", "address", "city", "nfce_number", "payment_method", mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Optional[str]:
        text = " ".join(str(v).split()) if v is not None else ""
        return text or None

    @field_validator("cnpj", mode="before")
    @classmethod
    def _cnpj(cls, v: Any) -> Optional[str]:
        value = normalize_cnpj(v)
        return value if cnpj_is_valid(value) else None  # CNPJ mal lido criaria mercado duplicado

    @field_validator("access_key", mode="before")
    @classmethod
    def _access_key(cls, v: Any) -> Optional[str]:
        digits = only_digits(v)
        return digits if access_key_is_valid(digits) else None

    @model_validator(mode="after")
    def _cnpj_from_access_key(self) -> "ReceiptExtraction":
        # A chave de acesso carrega o CNPJ do emitente nas posições 7-20.
        if self.access_key:
            key_cnpj = self.access_key[6:20]
            if self.cnpj is None and cnpj_is_valid(key_cnpj):
                self.cnpj = key_cnpj
        return self

    @field_validator("purchased_at", mode="before")
    @classmethod
    def _purchased_at(cls, v: Any) -> Optional[datetime]:
        return parse_datetime(v)

    @field_validator("discount_total", mode="before")
    @classmethod
    def _discount_total(cls, v: Any) -> Decimal:
        d = to_decimal(v)
        return abs(d) if d is not None else Decimal("0")

    @field_validator("total_amount", mode="before")
    @classmethod
    def _total_amount(cls, v: Any) -> Optional[Decimal]:
        return to_decimal(v)

    @model_validator(mode="before")
    @classmethod
    def _drop_broken_items(cls, data: Any) -> Any:
        # Um item sem preço legível não pode derrubar a nota inteira: ele é
        # descartado com um aviso, e a validação por soma acusa a diferença.
        if not isinstance(data, dict):
            return data
        data = dict(data)
        raw_items = data.get("items")
        if not isinstance(raw_items, list):
            data["items"] = []
            return data
        kept, dropped = [], 0
        for raw in raw_items:
            if isinstance(raw, dict) and to_decimal(raw.get("total_price")) is not None:
                kept.append(raw)
            else:
                dropped += 1
        data["items"] = kept
        if dropped:
            warnings = data.get("warnings") or []
            if isinstance(warnings, str):
                warnings = [warnings]
            data["warnings"] = [*warnings, f"{dropped} item(ns) sem valor legível foram ignorados"]
        return data

    @field_validator("warnings", mode="before")
    @classmethod
    def _warnings(cls, v: Any) -> list[str]:
        if not v:
            return []
        if isinstance(v, str):
            return [v]
        return [str(w) for w in v if w]

    @property
    def display_store_name(self) -> str:
        return self.store_name or self.legal_name or "Loja não identificada"
