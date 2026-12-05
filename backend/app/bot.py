"""Regras do bot: recebe o update do Telegram e decide o que fazer.

Cada update vale pra casa do chat: `ALLOWED_CHAT_IDS` é a primeira barreira; depois
o chat precisa estar vinculado (`household_members.telegram_chat_id`). Sem vínculo o bot
responde `CHAT_SEM_CASA` e não grava nada. Com vínculo, tudo roda em sessões presas
àquela casa (`tenant_factory`).

Fluxo de uma foto de nota:
  baixa do Telegram -> prepara a imagem -> Gemini extrai -> valida a soma
  -> soma bate: salva direto (Storage + banco)
  -> soma não bate: guarda como pendente e pergunta com botões

Texto livre:
  "abasteci 40L a 6,19"  -> abastecimento (parser determinístico, app/fuel.py)
  qualquer outra frase   -> pergunta para o assistente (RAG + function calling)
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import consumo, fuel, messages, repository
from app.assistente.tools import ToolContext
from app.config import Settings
from app.db import session_scope
from app.invest.bot import CALLBACK_PREFIX as INVEST_PREFIX
from app.invest.bot import InvestBot, is_spreadsheet
from app.models import HouseholdMember
from app.receipt_flow import ReceiptFlow
from app.services.extractor import GeminiExtractor
from app.services.storage import ReceiptStorage
from app.services.validation import ValidationResult
from app.telegram_api import TelegramAPI, TelegramError, inline_keyboard
from app.tenant import system_factory, tenant_factory

logger = logging.getLogger(__name__)

CALLBACK_PREFIX = "rc"
FUEL_PREFIX = "fu"  # fu:undo:<fillup_id> -> desfaz um "abasteci ..."


@dataclass
class IncomingFile:
    file_id: str
    mime_type: str  # image/jpeg | application/pdf


@dataclass
class ChatHousehold:
    """A casa do chat para um update: sessões presas a ela e o fluxo da nota."""
    household_id: uuid.UUID
    sessions: sessionmaker
    flow: ReceiptFlow


class BotService:
    def __init__(
        self,
        settings: Settings,
        telegram: TelegramAPI,
        extractor: GeminiExtractor,
        storage: ReceiptStorage,
        session_factory: sessionmaker,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        embedder=None,
        assistant=None,
    ) -> None:
        self.settings = settings
        self.tg = telegram
        self.extractor = extractor
        self.storage = storage
        self.base = session_factory  # só serve de bind: nunca abre sessão direto
        self.system = system_factory(session_factory)  # processed_updates e household_members são globais
        self.now = now
        self.tz = ZoneInfo(settings.timezone)
        self.embedder = embedder  # RAG: embeddings dos produtos (None = sem busca semântica)
        self.assistant = assistant  # perguntas em texto livre (None = desligado)
        self.invest = InvestBot(
            telegram, now=now, brapi_token=settings.brapi_token, timezone_name=settings.timezone
        )

    # ------------------------------------------------------------ casa do chat
    def household_for_chat(self, chat_id: int) -> Optional[uuid.UUID]:
        with session_scope(self.system) as session:
            return session.scalar(
                select(HouseholdMember.household_id).where(HouseholdMember.telegram_chat_id == chat_id)
            )

    def _chat_household(self, chat_id: int) -> Optional[ChatHousehold]:
        household_id = self.household_for_chat(chat_id)
        if household_id is None:
            logger.info("chat %s sem casa vinculada", chat_id)
            return None
        sessions = tenant_factory(self.base, household_id)
        flow = ReceiptFlow(self.settings, self.extractor, self.storage, sessions, household_id, self.embedder)
        return ChatHousehold(household_id, sessions, flow)

    # ------------------------------------------------------------ entrada
    def handle_update(self, update: dict[str, Any]) -> None:
        update_id = update.get("update_id")
        if update_id is not None:
            with session_scope(self.system) as session:
                if not repository.mark_update_processed(session, int(update_id)):
                    logger.info("update %s repetido (reenvio do Telegram), ignorando", update_id)
                    return

        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
        elif "message" in update:
            self._handle_message(update["message"])

    def _authorized(self, chat_id: int) -> bool:
        if self.settings.is_chat_allowed(chat_id):
            return True
        logger.warning("chat %s não autorizado", chat_id)
        return False

    # ------------------------------------------------------------ mensagens
    def _handle_message(self, message: dict[str, Any]) -> None:
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None:
            return
        if not self._authorized(chat_id):
            self.tg.send_message(chat_id, messages.NOT_ALLOWED.format(chat_id=chat_id))
            return

        text = (message.get("text") or "").strip()
        if text.startswith("/") and self._command_name(text) == "/id":
            # vale sem casa: é com esse número que o titular vincula o chat (não grava nada)
            self.tg.send_message(chat_id, f"Seu chat_id: <code>{chat_id}</code>")
            return
        casa = self._chat_household(chat_id)
        if casa is None:
            self.tg.send_message(chat_id, messages.CHAT_SEM_CASA)
            return

        document = message.get("document") or {}
        if document.get("file_id") and is_spreadsheet(document):
            self.invest.handle_spreadsheet(casa.sessions, chat_id, message["message_id"], document)
            return

        incoming = self._incoming_file(message)
        if incoming:
            self._process_receipt(casa, chat_id, message["message_id"], incoming, message.get("date"))
            return

        if text.startswith("/"):
            self._handle_command(casa, chat_id, text)
        elif fuel.looks_like_fuel(text):
            self._fuel_text(casa, chat_id, text)
        elif text:
            self._ask(casa, chat_id, message["message_id"], text)
        elif message.get("document"):
            self.tg.send_message(
                chat_id,
                "Esse tipo de arquivo eu não leio. Mande a nota como foto, imagem ou PDF, "
                "ou a planilha de posição da B3 (.xlsx).",
            )

    @staticmethod
    def _incoming_file(message: dict[str, Any]) -> Optional[IncomingFile]:
        photos = message.get("photo")
        if photos:
            return IncomingFile(photos[-1]["file_id"], "image/jpeg")  # último = maior resolução
        doc = message.get("document") or {}
        mime = (doc.get("mime_type") or "").lower()
        if doc.get("file_id") and (mime.startswith("image/") or mime == "application/pdf"):
            return IncomingFile(doc["file_id"], mime)
        return None

    @staticmethod
    def _command_name(text: str) -> str:
        return text.split()[0].split("@")[0].lower()

    def _handle_command(self, casa: ChatHousehold, chat_id: int, text: str) -> None:
        command = self._command_name(text)
        if self.invest.handles(command):
            self.invest.handle_command(casa.sessions, chat_id, command, text[len(text.split()[0]):].strip())
        elif command == "/start":
            self.tg.send_message(chat_id, messages.WELCOME)
        elif command in ("/ajuda", "/help"):
            self.tg.send_message(chat_id, messages.HELP)
        elif command == "/ultimas":
            with session_scope(casa.sessions) as session:
                text_out = messages.recent(repository.recent_receipts(session, limit=5))
            self.tg.send_message(chat_id, text_out)
        elif command in ("/mes", "/semana"):
            period = "mes" if command == "/mes" else "semana"
            with session_scope(casa.sessions) as session:
                summary = consumo.spending_summary(session, period, self._today(), self.settings.timezone)
            self.tg.send_message(chat_id, messages.consumo(summary))
        elif command == "/combustivel":
            with session_scope(casa.sessions) as session:
                text_out = messages.fuel_report(consumo.fuel_summary(session))
            self.tg.send_message(chat_id, text_out)
        else:
            self.tg.send_message(chat_id, messages.UNKNOWN_TEXT)

    def _today(self):
        return self.now().astimezone(self.tz).date()

    # ------------------------------------------------------------ combustível
    def _fuel_text(self, casa: ChatHousehold, chat_id: int, text: str) -> None:
        data = fuel.parse_fuel_text(text, self._today())
        if data is None:
            self.tg.send_message(chat_id, messages.FUEL_USAGE)
            return
        with session_scope(casa.sessions) as session:
            fill = fuel.create_from_text(session, data)
            text_out, fill_id = messages.fuel_saved(fill), fill.id
        self.tg.send_message(chat_id, text_out,
                             reply_markup=inline_keyboard([[("↩️ Desfazer", f"{FUEL_PREFIX}:undo:{fill_id}")]]))

    def _fuel_callback(self, casa: ChatHousehold, chat_id: int, message_id: int, callback_id: str, data: str) -> None:
        with session_scope(casa.sessions) as session:
            deleted = fuel.delete_typed(session, data.split(":")[-1])
        if not deleted:
            self.tg.answer_callback_query(callback_id, "Esse abastecimento já não existe.")
            return
        self.tg.edit_message_text(chat_id, message_id, "↩️ Abastecimento desfeito.")
        self.tg.answer_callback_query(callback_id, "Desfeito")

    # ------------------------------------------------------------ perguntas (RAG)
    def _ask(self, casa: ChatHousehold, chat_id: int, message_id: int, question: str) -> None:
        if self.assistant is None or self.embedder is None:
            self.tg.send_message(chat_id, messages.ASSISTANT_OFF)
            return
        self.tg.send_chat_action(chat_id, "typing")
        ctx = ToolContext(casa.sessions, self.embedder, self.settings.timezone, self._today())
        try:
            answer = self.assistant.ask(ctx, question)
        except Exception as exc:  # noqa: BLE001 — a pergunta falhar não pode derrubar o webhook
            logger.error("assistente falhou: %s", exc)
            answer = "Não consegui responder agora. Tente de novo em instantes ou use /semana, /mes, /combustivel."
        self.tg.send_message(chat_id, escape(answer), reply_to_message_id=message_id)

    # ------------------------------------------------------------ nota fiscal
    def _process_receipt(
        self, casa: ChatHousehold, chat_id: int, message_id: int, incoming: IncomingFile, message_date: Optional[int]
    ) -> None:
        status = self.tg.send_message(chat_id, messages.READING, reply_to_message_id=message_id)
        status_id = status["message_id"]

        def reply(text: str, markup: Optional[dict] = None) -> None:
            self.tg.edit_message_text(chat_id, status_id, text, reply_markup=markup)

        try:
            raw_bytes = self.tg.download_file(incoming.file_id)
        except TelegramError as exc:
            logger.error("download do Telegram falhou: %s", exc)
            reply(messages.unreadable("Não consegui baixar a imagem do Telegram. Tente enviar de novo."))
            return

        self.tg.send_chat_action(chat_id)
        sent_at = datetime.fromtimestamp(message_date, tz=timezone.utc) if message_date else self.now()
        out = casa.flow.process(raw_bytes, incoming.mime_type, sent_at, chat_id=chat_id)
        if out.status == "error":
            reply(messages.unreadable(out.error or "Não consegui ler a nota."))
        elif out.status == "no_items":
            reply(messages.no_items())
        elif out.status == "duplicate":
            reply(messages.duplicate(out.receipt) if out.receipt else "♻️ Essa nota já estava salva. Não salvei de novo.")
        elif out.status == "saved":
            reply(messages.saved(out.receipt, out.extraction, out.line_issues))
        else:
            reply(
                messages.needs_confirmation(out.extraction, out.validation),
                self._confirmation_keyboard(out.pending_id, out.validation),
            )

    @staticmethod
    def _confirmation_keyboard(pending_id: uuid.UUID, validation: ValidationResult) -> dict:
        rows = []
        if validation.total_amount is not None:
            rows.append(
                [(f"✅ Salvar com total da nota ({messages.brl(validation.total_amount)})", f"{CALLBACK_PREFIX}:{pending_id}:total")]
            )
        rows.append(
            [(f"🧮 Salvar com soma dos itens ({messages.brl(validation.items_sum)})", f"{CALLBACK_PREFIX}:{pending_id}:sum")]
        )
        rows.append([("🗑️ Descartar", f"{CALLBACK_PREFIX}:{pending_id}:discard")])
        return inline_keyboard(rows)

    # ------------------------------------------------------------ botões
    def _handle_callback(self, callback: dict[str, Any]) -> None:
        callback_id = callback.get("id")
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        message_id = message.get("message_id")
        if chat_id is None or not self._authorized(chat_id):
            if callback_id:
                self.tg.answer_callback_query(callback_id, "Não autorizado")
            return
        casa = self._chat_household(chat_id)
        if casa is None:
            self.tg.answer_callback_query(callback_id)
            self.tg.send_message(chat_id, messages.CHAT_SEM_CASA)
            return

        data = callback.get("data") or ""
        if data.startswith(f"{INVEST_PREFIX}:"):
            self.invest.handle_callback(casa.sessions, chat_id, message_id, callback_id, data)
            return
        if data.startswith(f"{FUEL_PREFIX}:undo:"):
            self._fuel_callback(casa, chat_id, message_id, callback_id, data)
            return
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != CALLBACK_PREFIX or parts[2] not in ("total", "sum", "discard"):
            self.tg.answer_callback_query(callback_id)
            return
        _, pending_id, action = parts

        out = casa.flow.resolve(pending_id, action, chat_id=chat_id)
        if out.status in ("not_found", "resolved"):
            self.tg.answer_callback_query(callback_id, "Essa nota já foi resolvida.")
            self.tg.edit_message_text(chat_id, message_id, "Essa nota já foi resolvida. ✔️")
            return
        if out.status == "no_total":
            self.tg.answer_callback_query(callback_id, "Essa nota não tem total lido.")
            return
        if out.status == "discarded":
            text, toast = messages.discarded(), "Descartada"
        elif out.status == "duplicate":
            text = messages.duplicate(out.receipt) if out.receipt else "♻️ Essa nota já estava salva. Não salvei de novo."
            toast = "Já estava salva"
        else:
            text, toast = messages.saved(out.receipt, out.extraction), "Salva!"

        self.tg.edit_message_text(chat_id, message_id, text)
        self.tg.answer_callback_query(callback_id, toast)
