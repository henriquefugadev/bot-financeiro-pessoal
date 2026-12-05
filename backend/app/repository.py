"""Acesso ao banco: mercados, notas, pendências e consultas de resumo."""
from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import PendingReceipt, ProcessedUpdate, Receipt, ReceiptItem, Store
from app.schemas import ReceiptExtraction
from app.services.validation import money, total_discount

logger = logging.getLogger(__name__)

# palavras que não ajudam a diferenciar um mercado do outro
_STORE_STOPWORDS = {
    "LTDA", "ME", "EPP", "EIRELI", "SA", "S/A", "CIA", "COMERCIO", "COM", "DE", "DA", "DO", "DOS", "DAS", "E",
    "SUPERMERCADO", "SUPERMERCADOS", "MERCADO", "MERCADOS", "ATACADO", "ATACADISTA", "VAREJO", "VAREJISTA",
    "LOJA", "LOJAS", "FILIAL", "ALIMENTOS", "DISTRIBUIDORA", "MINIMERCADO", "MERCEARIA",
}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_text(text: str) -> str:
    text = strip_accents(text or "").upper()
    text = re.sub(r"[^A-Z0-9 ]+", " ", text)
    return " ".join(text.split())


def normalize_store_name(name: str) -> str:
    tokens = [t for t in normalize_text(name).split() if t not in _STORE_STOPWORDS]
    return " ".join(tokens)


def normalize_item_category(raw) -> Optional[str]:
    from app.consumo import normalize_item_category as _norm  # evita import circular

    return _norm(raw)


def normalize_product_name(name: str) -> str:
    """Base pra comparar o mesmo produto entre notas (Fase 2)."""
    text = normalize_text(name)
    text = re.sub(r"^(PROMOCAO|PROMO|OFERTA)\s+", "", text)
    return text


def store_names_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    common = ta & tb
    # "EXTRA" x "EXTRA HIPER": um contém o outro e a palavra em comum não é curta demais
    if common and (ta <= tb or tb <= ta) and max(len(t) for t in common) >= 4:
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.9


# ---------------------------------------------------------------- updates
def mark_update_processed(session: Session, update_id: int) -> bool:
    """True se é a primeira vez que vemos esse update_id."""
    try:
        with session.begin_nested():
            session.add(ProcessedUpdate(update_id=update_id))
            session.flush()
        return True
    except IntegrityError:
        return False


def purge_old_updates(session: Session, days: int = 7) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    result = session.execute(delete(ProcessedUpdate).where(ProcessedUpdate.created_at < cutoff))
    return result.rowcount or 0


# ---------------------------------------------------------------- stores
def find_or_create_store(session: Session, extraction: ReceiptExtraction) -> Store:
    name = extraction.display_store_name
    normalized = normalize_store_name(name) or normalize_text(name)

    if extraction.cnpj:
        store = session.scalar(select(Store).where(Store.cnpj == extraction.cnpj))
        if store:
            return store

    # sem CNPJ (ou CNPJ novo): tenta casar pelo nome com mercados ainda sem CNPJ
    candidates = session.scalars(select(Store).where(Store.cnpj.is_(None))).all()
    for store in candidates:
        if store_names_match(normalized, store.normalized_name or ""):
            if extraction.cnpj:
                store.cnpj = extraction.cnpj
            if not store.address and extraction.address:
                store.address = extraction.address
            if not store.legal_name and extraction.legal_name:
                store.legal_name = extraction.legal_name
            return store

    store = Store(
        cnpj=extraction.cnpj,
        name=name,
        legal_name=extraction.legal_name,
        normalized_name=normalized,
        address=extraction.address,
        city=extraction.city,
    )
    session.add(store)
    session.flush()
    logger.info("Novo mercado cadastrado: %s (cnpj=%s)", name, extraction.cnpj or "-")
    return store


# ---------------------------------------------------------------- receipts
def find_duplicate(session: Session, extraction: ReceiptExtraction, purchased_at: datetime) -> Optional[Receipt]:
    if extraction.access_key:
        found = session.scalar(select(Receipt).where(Receipt.access_key == extraction.access_key))
        if found:
            return found
    if extraction.total_amount is None:
        return None
    # sem chave de acesso: mesmo total no mesmo minuto é quase certamente a mesma nota
    window = timedelta(minutes=1)
    return session.scalar(
        select(Receipt).where(
            Receipt.total_amount == money(extraction.total_amount),
            Receipt.purchased_at >= purchased_at - window,
            Receipt.purchased_at <= purchased_at + window,
        )
    )


def save_receipt(
    session: Session,
    extraction: ReceiptExtraction,
    *,
    purchased_at: datetime,
    items_sum: Decimal,
    total_amount: Decimal,
    confirmation_mode: str,
    image_path: Optional[str],
    chat_id: Optional[int],
    model: Optional[str],
    raw: Optional[dict],
) -> Receipt:
    store = find_or_create_store(session, extraction)
    receipt = Receipt(
        store=store,
        purchased_at=purchased_at,
        total_amount=money(total_amount),
        items_sum=money(items_sum),
        discount_amount=money(total_discount(extraction)),
        access_key=extraction.access_key,
        nfce_number=extraction.nfce_number,
        payment_method=extraction.payment_method,
        extraction_confirmed=True,
        confirmation_mode=confirmation_mode,
        extraction_model=model,
        raw_extraction=raw,
        image_path=image_path,
        telegram_chat_id=chat_id,
    )
    for idx, item in enumerate(extraction.items, start=1):
        receipt.items.append(
            ReceiptItem(
                line_number=item.line_number or idx,
                product_name=item.description,
                normalized_name=normalize_product_name(item.description),
                product_code=item.code,
                quantity=item.quantity,
                unit=(item.unit or "")[:10] or None,
                unit_price=item.unit_price,
                total_price=money(item.total_price),
                discount=money(item.discount),
                category=normalize_item_category(item.category),
            )
        )
    session.add(receipt)
    session.flush()
    # cupom de posto: a nota vira "Combustível" e o item de combustível vira um abastecimento
    from app.fuel import attach_fillup  # import aqui: fuel usa helpers deste módulo

    attach_fillup(session, receipt)
    logger.info(
        "Nota salva: %s | %s | R$ %s | %d itens | modo=%s",
        receipt.id, store.name, receipt.total_amount, len(receipt.items), confirmation_mode,
    )
    return receipt


# ---------------------------------------------------------------- pending
def create_pending(
    session: Session,
    *,
    chat_id: int,
    extraction: ReceiptExtraction,
    model: Optional[str],
    image_path: Optional[str],
) -> PendingReceipt:
    pending = PendingReceipt(
        chat_id=chat_id,
        extraction=extraction.model_dump(mode="json"),
        extraction_model=model,
        image_path=image_path,
    )
    session.add(pending)
    session.flush()
    return pending


def get_pending(session: Session, pending_id: str, chat_id: int) -> Optional[PendingReceipt]:
    try:
        pid = uuid.UUID(pending_id)
    except ValueError:
        return None
    return session.scalar(
        select(PendingReceipt).where(PendingReceipt.id == pid, PendingReceipt.chat_id == chat_id).with_for_update()
    )


# ---------------------------------------------------------------- consultas
@dataclass
class MonthSummary:
    total: Decimal
    count: int
    top_stores: list[tuple[str, Decimal]]


def month_bounds(year: int, month: int, tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    start = datetime(year, month, 1, tzinfo=zone)
    end = datetime(year + (month == 12), (month % 12) + 1, 1, tzinfo=zone)
    return start, end


def month_summary(session: Session, year: int, month: int, tz: str) -> MonthSummary:
    start, end = month_bounds(year, month, tz)
    in_month = (Receipt.purchased_at >= start, Receipt.purchased_at < end)
    total, count = session.execute(
        select(func.coalesce(func.sum(Receipt.total_amount), 0), func.count(Receipt.id)).where(*in_month)
    ).one()
    rows = session.execute(
        select(Store.name, func.sum(Receipt.total_amount).label("t"))
        .join(Store, Receipt.store_id == Store.id)
        .where(*in_month)
        .group_by(Store.name)
        .order_by(func.sum(Receipt.total_amount).desc())
        .limit(3)
    ).all()
    return MonthSummary(Decimal(total), int(count), [(n, Decimal(t)) for n, t in rows])


def recent_receipts(session: Session, limit: int = 5) -> list[Receipt]:
    return list(
        session.scalars(
            select(Receipt)
            .options(selectinload(Receipt.store), selectinload(Receipt.items))
            .order_by(Receipt.purchased_at.desc())
            .limit(limit)
        )
    )
