"""Processamento de uma nota fiscal, igual pro bot e pro site.

  prepara a imagem -> Gemini extrai -> valida a soma -> duplicata?
  -> soma bate: salva direto (Storage + banco)
  -> soma não bate: guarda como pendente; quem chamou pergunta ao usuário
     ("salvar com total da nota" / "com a soma dos itens" / "descartar") e chama `resolve`.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload, sessionmaker

from app import repository
from app.db import session_scope
from app.models import PendingReceipt, Receipt
from app.schemas import ReceiptExtraction
from app.services.extractor import ExtractionError
from app.services.images import ImageError, prepare_image
from app.services.storage import StorageError
from app.services.validation import ValidationResult, validate_extraction

logger = logging.getLogger(__name__)

MAX_DATE_DRIFT = timedelta(days=400)
ACTIONS = ("total", "sum", "discard")


def _warn(extraction: ReceiptExtraction, message: str) -> None:
    if message not in extraction.warnings:
        extraction.warnings.append(message)


@dataclass
class Outcome:
    # saved | pending | duplicate | no_items | error | discarded | resolved | not_found | no_total
    status: str
    error: Optional[str] = None
    receipt: Optional[Receipt] = None
    pending_id: Optional[uuid.UUID] = None
    extraction: Optional[ReceiptExtraction] = None
    validation: Optional[ValidationResult] = None
    line_issues: list[str] = field(default_factory=list)


class ReceiptFlow:
    def __init__(self, settings, extractor, storage, session_factory: sessionmaker, household_id: uuid.UUID,
                 embedder=None) -> None:
        self.settings = settings
        self.embedder = embedder  # RAG: indexa os nomes de produto novos depois de salvar
        self.extractor = extractor
        self.storage = storage
        self.sessions = session_factory
        self.household_id = household_id
        self.tz = ZoneInfo(settings.timezone)

    # ------------------------------------------------------------ nova nota
    def process(self, raw: bytes, mime: str, sent_at: datetime, chat_id: Optional[int] = None) -> Outcome:
        try:
            if mime == "application/pdf":
                content = raw
            else:
                content, mime = prepare_image(raw), "image/jpeg"
        except ImageError as exc:
            return Outcome("error", error=str(exc))

        try:
            result = self.extractor.extract(content, mime)
        except ExtractionError as exc:
            return Outcome("error", error=str(exc))

        extraction = result.extraction
        validation = validate_extraction(extraction, self.settings.sum_tolerance)
        if validation.reason == "no_items":
            return Outcome("no_items", extraction=extraction, validation=validation)

        purchased_at = self.purchased_at(extraction, sent_at)
        with session_scope(self.sessions) as session:
            dup = repository.find_duplicate(session, extraction, purchased_at)
            if dup:
                _ = dup.store, dup.items  # carrega antes de fechar a sessão
                return Outcome("duplicate", receipt=dup, extraction=extraction)

        image_path = self._upload(content, mime, purchased_at)
        try:
            with session_scope(self.sessions) as session:
                if validation.ok:
                    receipt = repository.save_receipt(
                        session,
                        extraction,
                        purchased_at=purchased_at,
                        items_sum=validation.items_sum,
                        total_amount=validation.total_amount,
                        confirmation_mode="auto",
                        image_path=image_path,
                        chat_id=chat_id,
                        model=result.model,
                        raw=result.raw,
                    )
                    out = Outcome("saved", receipt=receipt, extraction=extraction, validation=validation,
                                  line_issues=validation.line_issues)
                else:
                    pending = repository.create_pending(
                        session, chat_id=chat_id, extraction=extraction, model=result.model, image_path=image_path
                    )
                    return Outcome("pending", pending_id=pending.id, extraction=extraction, validation=validation)
        except IntegrityError:
            logger.info("nota duplicada detectada pela constraint do banco")
            return Outcome("duplicate", extraction=extraction)
        self.index_products()
        return out

    # ------------------------------------------------------------ pendência
    def resolve(self, pending_id: str, action: str, chat_id: Optional[int] = None) -> Outcome:
        if action not in ACTIONS:
            raise ValueError(f"ação inválida: {action!r}")
        try:
            with session_scope(self.sessions) as session:
                pending = self._get_pending(session, pending_id, chat_id)
                if pending is None:
                    return Outcome("not_found")
                if pending.status != "pending":
                    return Outcome("resolved")
                if action == "discard":
                    pending.status = "discarded"
                    return Outcome("discarded")

                extraction = ReceiptExtraction.model_validate(pending.extraction)
                validation = validate_extraction(extraction, self.settings.sum_tolerance)
                total = validation.total_amount if action == "total" else validation.items_sum
                if total is None:
                    return Outcome("no_total")
                purchased_at = self.purchased_at(extraction, pending.created_at)
                dup = repository.find_duplicate(session, extraction, purchased_at)
                if dup:
                    pending.status = "discarded"
                    _ = dup.store, dup.items
                    return Outcome("duplicate", receipt=dup, extraction=extraction)
                receipt = repository.save_receipt(
                    session,
                    extraction,
                    purchased_at=purchased_at,
                    items_sum=validation.items_sum,
                    total_amount=total,
                    confirmation_mode="user_total" if action == "total" else "user_sum",
                    image_path=pending.image_path,
                    chat_id=chat_id,
                    model=pending.extraction_model,
                    raw=pending.extraction,
                )
                pending.status = "saved"
                pending.receipt_id = receipt.id
                out = Outcome("saved", receipt=receipt, extraction=extraction, validation=validation)
        except IntegrityError:
            return Outcome("duplicate")
        self.index_products()
        return out

    def index_products(self) -> int:
        """RAG: embedding dos nomes de produto ainda sem vetor. Falha aqui não desfaz a nota
        (o script reindexar_produtos.py completa depois)."""
        if self.embedder is None:
            return 0
        from app.rag.embeddings import EmbeddingError
        from app.rag.index import index_products

        try:
            with session_scope(self.sessions) as session:
                return index_products(session, self.embedder)
        except (EmbeddingError, Exception) as exc:  # noqa: BLE001 — nunca derruba o salvamento
            logger.warning("RAG: indexação falhou (%s); rode scripts/reindexar_produtos.py", exc)
            return 0

    @staticmethod
    def _get_pending(session, pending_id: str, chat_id: Optional[int]) -> Optional[PendingReceipt]:
        try:
            pid = uuid.UUID(str(pending_id))
        except ValueError:
            return None
        cond = PendingReceipt.chat_id == chat_id if chat_id is not None else PendingReceipt.chat_id.is_(None)
        return session.scalar(select(PendingReceipt).where(PendingReceipt.id == pid, cond).with_for_update())

    # ------------------------------------------------------------ auxiliares
    def purchased_at(self, extraction: ReceiptExtraction, sent_at: datetime) -> datetime:
        if sent_at.tzinfo is None:  # SQLite devolve created_at sem fuso; foi gravado em UTC
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        value = extraction.purchased_at
        if value is None:
            _warn(extraction, "data da compra não lida; usei a data do envio")
            return sent_at
        if value.tzinfo is None:
            value = value.replace(tzinfo=self.tz)
        if abs(value - sent_at) > MAX_DATE_DRIFT:
            _warn(extraction, f"data lida ({value:%d/%m/%Y}) parece errada; usei a data do envio")
            return sent_at
        return value

    def _upload(self, content: bytes, mime: str, purchased_at: datetime) -> Optional[str]:
        """Falha no Storage não impede salvar os dados da nota."""
        if not self.storage.configured:
            logger.warning("Storage não configurado: nota será salva sem imagem")
            return None
        ext = "pdf" if mime == "application/pdf" else "jpg"
        local = purchased_at.astimezone(self.tz)
        path = f"{self.household_id}/{local:%Y/%m}/{uuid.uuid4()}.{ext}"
        try:
            return self.storage.upload(content, path, content_type=mime)
        except StorageError as exc:
            logger.error("upload da imagem falhou: %s", exc)
            return None


def get_receipt(session, receipt_id) -> Optional[Receipt]:
    try:
        rid = uuid.UUID(str(receipt_id))
    except ValueError:
        return None
    return session.scalar(
        select(Receipt).options(selectinload(Receipt.store), selectinload(Receipt.items)).where(Receipt.id == rid)
    )


def delete_receipt(session, receipt_id) -> Optional[str]:
    """Apaga a nota do banco (itens vão junto). Devolve o caminho da foto ("" se não tinha)
    ou None se a nota não existe. A foto sai do bucket com `remove_image` depois do commit."""
    receipt = get_receipt(session, receipt_id)
    if receipt is None:
        return None
    path = receipt.image_path or ""
    for p in session.scalars(select(PendingReceipt).where(PendingReceipt.receipt_id == receipt.id)):
        p.receipt_id = None
    session.delete(receipt)
    session.flush()
    return path


def remove_image(storage, path: str) -> bool:
    """Falha no Storage não desfaz a exclusão: a foto órfã só ocupa espaço."""
    if not path or not getattr(storage, "configured", False):
        return False
    try:
        storage.delete(path)
        return True
    except StorageError as exc:
        logger.error("não consegui apagar a foto %s: %s", path, exc)
        return False
