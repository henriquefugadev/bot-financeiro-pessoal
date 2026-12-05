"""Parte de investimentos do bot do Telegram (chamada pelo BotService).

Comandos: /aporte /carteira /metas /pos (e a planilha .xlsx da B3).
Callbacks usam o prefixo "iv" (as notas fiscais usam "rc"):
  iv:imp:<import_id>:ok|no   -> aplicar/cancelar planilha da B3
  iv:sug:<suggestion_id>:ok|no -> "fiz assim" / descartar sugestão de aporte
"""
from __future__ import annotations

import dataclasses
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from app.db import session_scope
from app.invest import report
from app.invest import repository as inv_repo
from app.invest.b3_import import (
    XLSX_MIME,
    B3ImportError,
    apply_positions,
    diff_positions,
    parse_b3_positions,
    positions_from_json,
    positions_to_json,
)
from app.invest.engine import PolicyError, Suggestion, suggest
from app.invest.policy import Policy, load_policy
from app.invest.web import outside_positions
from app.invest.prices import PriceInfo, default_providers, latest_prices, latest_series, refresh_prices
from app.models import InvAsset, InvHolding, InvImport, InvSuggestion, InvTransaction
from app.telegram_api import TelegramError, inline_keyboard

logger = logging.getLogger(__name__)

CALLBACK_PREFIX = "iv"
COMMANDS = ("/aporte", "/carteira", "/metas", "/pos")
WEBHOOK_PRICE_BUDGET_S = 2  # o webhook divide os ~10 s do Hobby; o cron diário cobre o resto
SUGGESTION_TTL = timedelta(days=7)  # depois disso a cotação já mudou demais
CENT = Decimal("0.01")

AMOUNT_USAGE = (
    "Use assim: <code>/aporte 1500</code>\n"
    "Com proventos à mão: <code>/aporte 1500+87,30</code> (o segundo valor vai direto pro objetivo de renda)."
)
POS_USAGE = (
    "Use assim:\n<code>/pos CODIGO QUANTIDADE</code> (ex: <code>/pos VOO 0,75</code>)\n"
    "<code>/pos CODIGO R$VALOR</code> (ex: <code>/pos TESOURO_SELIC R$2.000</code>)"
)

_THOUSANDS = re.compile(r"^\d{1,3}(\.\d{3})+(,\d{1,2})?$")
_COMMA_DECIMAL = re.compile(r"^\d+(,\d{1,2})?$")
_DOT_DECIMAL = re.compile(r"^\d+(\.\d{1,2})?$")
_QUANTITY = re.compile(r"^\d+([.,]\d+)?$")


def _money(text: str) -> Optional[Decimal]:
    t = text.strip().upper().replace("R$", "").replace(" ", "")
    if _THOUSANDS.match(t):
        return Decimal(t.replace(".", "").replace(",", "."))
    if _COMMA_DECIMAL.match(t):
        return Decimal(t.replace(",", "."))
    if _DOT_DECIMAL.match(t):
        return Decimal(t)
    return None


def parse_amount(text: str) -> Optional[tuple[Decimal, Optional[Decimal]]]:
    """'1500' | '1.500' | '1500,50' | '1500+87,30' -> (dinheiro novo, proventos ou None)."""
    parts = [p for p in text.split("+")]
    values = [_money(p) for p in parts]
    if not parts or any(v is None for v in values):
        return None
    new, *extra = values
    proventos = sum(extra, Decimal(0)) if extra else None
    if any(v <= 0 for v in extra) or new + (proventos or 0) <= 0:
        return None
    return new, proventos


def _quantity(text: str) -> Optional[Decimal]:
    t = text.strip()
    return Decimal(t.replace(",", ".")) if _QUANTITY.match(t) else None


def is_spreadsheet(document: dict[str, Any]) -> bool:
    mime = (document.get("mime_type") or "").lower()
    name = (document.get("file_name") or "").lower()
    return mime == XLSX_MIME or name.endswith(".xlsx")


def _uuid(value: str) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


class InvestBot:
    """Comandos de investimento. Não guarda fábrica de sessão: cada chamada recebe a
    fábrica da casa do chat (`tenant_factory`), montada pelo BotService a cada update."""

    def __init__(
        self,
        telegram,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        brapi_token: str = "",
        timezone_name: str = "America/Sao_Paulo",
    ) -> None:
        self.tg = telegram
        self.now = now
        self.tz = ZoneInfo(timezone_name)
        self.price_providers = lambda: default_providers(brapi_token)

    def handles(self, command: str) -> bool:
        return command in COMMANDS

    def handle_command(self, sessions: sessionmaker, chat_id: int, command: str, args: str) -> None:
        if command == "/aporte":
            self._aporte(sessions, chat_id, args)
        elif command == "/carteira":
            self._carteira(sessions, chat_id)
        elif command == "/metas":
            self._metas(sessions, chat_id)
        elif command == "/pos":
            self._pos(sessions, chat_id, args)

    # ------------------------------------------------------ política + cotações
    def _refresh(self, sessions: sessionmaker) -> None:
        """Busca só o que está velho; qualquer falha cai no cache."""
        try:
            providers, bcb = self.price_providers()
            with session_scope(sessions) as session:
                refresh_prices(session, providers, bcb, budget_s=WEBHOOK_PRICE_BUDGET_S)
        except Exception:  # noqa: BLE001
            logger.exception("atualização de cotações falhou; seguindo com o cache")

    @staticmethod
    def _market(session: Session) -> tuple[dict[str, PriceInfo], dict[str, Decimal], Optional[Decimal]]:
        latest = latest_prices(session)
        fx = latest_series(session, "USDBRL")
        return latest, {code: info.price for code, info in latest.items()}, (fx[1] if fx else None)

    def _policy(self, session: Session) -> tuple[Policy, dict[str, Any], dict[str, PriceInfo]]:
        latest, prices, usd = self._market(session)
        data = inv_repo.policy_dict_from_db(session, prices, usd)
        if not data["objetivos"]:
            raise PolicyError("Nenhuma política cadastrada. Rode backend/scripts/carregar_politica.py primeiro.")
        return load_policy(data), data, latest

    def _today(self) -> date:
        return self.now().astimezone(self.tz).date()

    @staticmethod
    def _prices_line(policy: Policy, latest: dict[str, PriceInfo]) -> str:
        used = [(latest[a.code].price_date, a.code) for g in policy.goals for a in g.assets if a.code in latest]
        if not used:
            return ""
        oldest, newest = min(used), max(used)
        if oldest[0] == newest[0]:
            return f"📈 Cotações de {oldest[0]:%d/%m/%Y}."
        return f"📈 Cotações de {oldest[0]:%d/%m} a {newest[0]:%d/%m/%Y} (mais antiga: {escape(oldest[1])})."

    # ------------------------------------------------------ /aporte
    def _aporte(self, sessions: sessionmaker, chat_id: int, args: str) -> None:
        parsed = parse_amount(args) if args.strip() else None
        if parsed is None:
            self.tg.send_message(chat_id, AMOUNT_USAGE)
            return
        new_money, manual_proventos = parsed
        self.tg.send_chat_action(chat_id)
        self._refresh(sessions)

        with session_scope(sessions) as session:
            try:
                policy, snapshot, latest = self._policy(session)
            except PolicyError as exc:
                self.tg.send_message(chat_id, f"⚠️ {escape(str(exc))}")
                return

            pending = session.query(InvTransaction).filter(
                InvTransaction.type == "provento", InvTransaction.suggestion_id.is_(None)
            ).all()
            if manual_proventos is not None:
                proventos, provento_ids = manual_proventos, []
            else:
                proventos = sum((t.amount for t in pending), Decimal(0))
                provento_ids = [str(t.id) for t in pending]
            reinvest = {}
            if proventos > 0:
                if policy.reinvest_goal:
                    reinvest = {policy.reinvest_goal: proventos}
                else:  # sem objetivo de renda: proventos entram como dinheiro novo
                    new_money += proventos

            try:
                result = suggest(new_money, policy.goals, self._today(), policy.min_order, reinvest=reinvest)
            except PolicyError as exc:
                self.tg.send_message(chat_id, f"⚠️ {escape(str(exc))}")
                return

            payload = _jsonable(dataclasses.asdict(result))
            payload["provento_ids"] = provento_ids
            payload["prices"] = {code: {"price": str(i.price), "currency": i.currency, "date": i.price_date.isoformat()}
                                 for code, i in latest.items()}
            row = InvSuggestion(reference_date=self._today(), amount=result.amount, policy_snapshot=snapshot,
                                result=payload, chat_id=chat_id, created_at=self.now())
            session.add(row)
            session.flush()
            suggestion_id = row.id
            text = report.format_suggestion(result, html=True)
            prices_line = self._prices_line(policy, latest)

        if prices_line:
            text += "\n" + prices_line
        markup = inline_keyboard([
            [("✅ Fiz assim", f"{CALLBACK_PREFIX}:sug:{suggestion_id}:ok"),
             ("❌ Descartar", f"{CALLBACK_PREFIX}:sug:{suggestion_id}:no")],
        ])
        self.tg.send_message(chat_id, text, reply_markup=markup)

    # ------------------------------------------------------ /carteira e /metas
    @staticmethod
    def _outside(session: Session, prices: dict[str, Decimal], usd: Optional[Decimal]):
        return outside_positions(session, prices, usd)

    def _carteira(self, sessions: sessionmaker, chat_id: int) -> None:
        with session_scope(sessions) as session:
            try:
                policy, _, latest = self._policy(session)
            except PolicyError as exc:
                self.tg.send_message(chat_id, f"⚠️ {escape(str(exc))}")
                return
            _, prices, usd = self._market(session)
            text = report.format_portfolio(policy, self._outside(session, prices, usd))
            line = self._prices_line(policy, latest)
        self.tg.send_message(chat_id, text + ("\n\n" + line if line else ""))

    def _metas(self, sessions: sessionmaker, chat_id: int) -> None:
        with session_scope(sessions) as session:
            try:
                policy, _, _ = self._policy(session)
            except PolicyError as exc:
                self.tg.send_message(chat_id, f"⚠️ {escape(str(exc))}")
                return
        self.tg.send_message(chat_id, report.format_goals(policy, self._today()))

    # ------------------------------------------------------ /pos
    def _pos(self, sessions: sessionmaker, chat_id: int, args: str) -> None:
        parts = args.split(None, 1)
        if len(parts) != 2:
            self.tg.send_message(chat_id, POS_USAGE)
            return
        code, raw = parts[0].upper(), parts[1].strip()
        is_money = raw.upper().startswith("R$")
        amount = _money(raw) if is_money else _quantity(raw)
        if amount is None:
            self.tg.send_message(chat_id, POS_USAGE)
            return

        with session_scope(sessions) as session:
            asset = session.query(InvAsset).filter_by(code=code).one_or_none()
            if asset is None:
                self.tg.send_message(
                    chat_id,
                    f"Não conheço <b>{escape(code)}</b>. Se é um ativo de vocês, cadastre no politica.yaml "
                    "e rode o carregar_politica.py (ou mande a planilha da B3).",
                )
                return
            if not is_money and asset.price_source is None:
                self.tg.send_message(
                    chat_id, f"{escape(code)} não tem cotação: informe o valor, ex: <code>/pos {escape(code)} R$VALOR</code>"
                )
                return
            holding = (
                session.query(InvHolding).filter_by(asset_id=asset.id)
                .order_by(InvHolding.goal_id.is_(None)).first()
            )
            if holding is None:
                account = inv_repo._account(session, {}, None, asset.market)
                holding = InvHolding(account_id=account.id, asset_id=asset.id)
                session.add(holding)

            if is_money:
                value_brl = amount
                if asset.currency == "USD":
                    fx = latest_series(session, "USDBRL")
                    if fx is None:
                        self.tg.send_message(chat_id, "Ainda não tenho a cotação do dólar. Tente de novo mais tarde.")
                        return
                    amount = (amount / fx[1]).quantize(CENT, rounding=ROUND_HALF_UP)
                holding.quantity, holding.manual_value = None, amount
                text = f"✅ <b>{escape(code)}</b>: valor atualizado pra {report.brl(value_brl)}."
            else:
                holding.quantity, holding.manual_value = amount, None
                text = f"✅ <b>{escape(code)}</b>: quantidade atualizada pra {report.qty(amount)}."
            holding.value_updated_at = self.now()
            if holding.goal_id is None:
                text += "\n⚠ Esse ativo está fora da política: não recebe aporte até entrar no politica.yaml."
        self.tg.send_message(chat_id, text)

    # ------------------------------------------------------ planilha da B3
    def handle_spreadsheet(
        self, sessions: sessionmaker, chat_id: int, message_id: int, document: dict[str, Any]
    ) -> None:
        status = self.tg.send_message(chat_id, "📊 Lendo a planilha da B3…", reply_to_message_id=message_id)

        def reply(text: str, markup: Optional[dict] = None) -> None:
            self.tg.edit_message_text(chat_id, status["message_id"], text, reply_markup=markup)

        try:
            positions = parse_b3_positions(self.tg.download_file(document["file_id"]))
        except B3ImportError as exc:
            reply(f"❌ {escape(str(exc))}")
            return
        except TelegramError as exc:
            logger.error("download da planilha falhou: %s", exc)
            reply("❌ Não consegui baixar o arquivo do Telegram. Tente enviar de novo.")
            return

        with session_scope(sessions) as session:
            diff = diff_positions(session, positions)
            if diff.empty:
                reply(report.format_import_diff(diff))
                return
            pending = InvImport(chat_id=chat_id, positions=positions_to_json(positions))
            session.add(pending)
            session.flush()
            pending_id = pending.id
        markup = inline_keyboard([
            [("✅ Aplicar", f"{CALLBACK_PREFIX}:imp:{pending_id}:ok"),
             ("❌ Cancelar", f"{CALLBACK_PREFIX}:imp:{pending_id}:no")],
        ])
        reply(report.format_import_diff(diff), markup)

    def _import_callback(
        self, sessions: sessionmaker, chat_id: int, message_id: int, callback_id: str, import_id: str, action: str
    ) -> None:
        with session_scope(sessions) as session:
            key = _uuid(import_id)
            pending = session.get(InvImport, key) if key else None
            if pending is None or pending.chat_id != chat_id or pending.status != "pending":
                self.tg.answer_callback_query(callback_id, "Essa planilha já foi resolvida.")
                return
            pending.decided_at = self.now()
            if action == "no":
                pending.status = "cancelled"
                text, toast = "Planilha cancelada. Nada foi alterado.", "Cancelada"
            else:
                diff = apply_positions(session, positions_from_json(pending.positions))
                pending.status = "applied"
                text, toast = report.format_import_applied(diff), "Aplicada"
        self.tg.edit_message_text(chat_id, message_id, text)
        self.tg.answer_callback_query(callback_id, toast)

    # ------------------------------------------------------ "fiz assim"
    def _suggestion_callback(
        self, sessions: sessionmaker, chat_id: int, message_id: int, callback_id: str, sug_id: str, action: str
    ) -> None:
        now = self.now()
        with session_scope(sessions) as session:
            key = _uuid(sug_id)
            sug = session.get(InvSuggestion, key) if key else None
            if sug is None or sug.chat_id != chat_id or sug.status != "sugerido":
                self.tg.answer_callback_query(callback_id, "Essa sugestão já foi resolvida.")
                return
            if action == "no":
                sug.status, sug.decided_at = "descartado", now
                toast, text = "Descartada", None
            else:
                created = sug.created_at if sug.created_at.tzinfo else sug.created_at.replace(tzinfo=timezone.utc)
                if now - created > SUGGESTION_TTL:
                    self.tg.answer_callback_query(callback_id, "Sugestão antiga: peça uma nova com /aporte.")
                    return
                # carteira única do casal: a mais nova de qualquer chat vale (descartada não conta)
                newer = (
                    session.query(InvSuggestion)
                    .filter(InvSuggestion.created_at > sug.created_at, InvSuggestion.status != "descartado")
                    .count()
                )
                if newer:
                    self.tg.answer_callback_query(callback_id, "Tem uma sugestão mais nova: use a última.")
                    return
                # a planilha aplicada depois já traz as compras feitas; somar de novo contaria em dobro
                imported = (
                    session.query(InvImport)
                    .filter(InvImport.status == "applied", InvImport.decided_at > sug.created_at)
                    .count()
                )
                if imported:
                    self.tg.answer_callback_query(
                        callback_id, "A planilha da B3 já atualizou a carteira depois dessa sugestão."
                    )
                    return
                count = self._execute(session, sug, now)
                sug.status, sug.decided_at = "executado", now
                toast = "Registrado!"
                text = (
                    f"✅ Registrei {count} compra(s) na carteira. Se alguma saiu diferente na corretora, "
                    "corrija com /pos ou mande a planilha da B3."
                )
        self.tg.edit_message_reply_markup(chat_id, message_id, None)
        self.tg.answer_callback_query(callback_id, toast)
        if text:
            self.tg.send_message(chat_id, text)

    @staticmethod
    def _execute(session: Session, sug: InvSuggestion, now: datetime) -> int:
        """Soma as ordens às posições e grava o log. Chamado uma vez só (status muda junto)."""
        from app.models import InvGoal

        goals = {g.code: g.id for g in session.query(InvGoal)}
        fx_row = latest_series(session, "USDBRL")
        count = 0
        for o in sug.result.get("orders", []):
            asset = session.query(InvAsset).filter_by(code=o["asset_code"]).one_or_none()
            if asset is None:
                logger.warning("fiz assim: ativo %s sumiu do cadastro", o["asset_code"])
                continue
            goal_id = goals.get(o["goal_code"])
            holding = (
                session.query(InvHolding).filter_by(asset_id=asset.id, goal_id=goal_id).first()
                or session.query(InvHolding).filter_by(asset_id=asset.id).first()
            )
            if holding is None:
                account = inv_repo._account(session, {}, None, asset.market)
                holding = InvHolding(account_id=account.id, asset_id=asset.id, goal_id=goal_id)
                session.add(holding)
                session.flush()
            amount = Decimal(o["amount"])
            quantity = Decimal(o["quantity"]) if o.get("quantity") is not None else None
            if quantity is not None and (holding.quantity is not None or holding.manual_value is None):
                holding.quantity = (holding.quantity or Decimal(0)) + quantity
            else:  # posição por valor (RF, genérico, ou cadastrada em R$): soma o valor na moeda do ativo
                native = amount
                if asset.currency == "USD":
                    native = (amount / fx_row[1]).quantize(CENT, rounding=ROUND_HALF_UP) if fx_row else amount
                holding.manual_value = (holding.manual_value or Decimal(0)) + native
            holding.value_updated_at = now
            session.add(
                InvTransaction(
                    account_id=holding.account_id, asset_id=asset.id, goal_id=goal_id, type="compra",
                    quantity=quantity, unit_price=Decimal(o["price"]) if o.get("price") is not None else None,
                    amount=amount, currency="BRL", executed_at=now, source="sugestao",
                    external_ref=f"{sug.id}:{asset.code}", suggestion_id=sug.id,
                )
            )
            count += 1
        for pid in sug.result.get("provento_ids", []):
            prov = session.get(InvTransaction, _uuid(pid))
            if prov is not None and prov.suggestion_id is None:
                prov.suggestion_id = sug.id
        session.flush()
        return count

    # ------------------------------------------------------ botões
    def handle_callback(self, sessions: sessionmaker, chat_id: int, message_id: int, callback_id: str, data: str) -> None:
        parts = data.split(":")
        if len(parts) == 4 and parts[3] in ("ok", "no") and parts[1] == "imp":
            self._import_callback(sessions, chat_id, message_id, callback_id, parts[2], parts[3])
        elif len(parts) == 4 and parts[3] in ("ok", "no") and parts[1] == "sug":
            self._suggestion_callback(sessions, chat_id, message_id, callback_id, parts[2], parts[3])
        else:
            self.tg.answer_callback_query(callback_id)
