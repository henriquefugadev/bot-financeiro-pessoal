"""API do dashboard web (/api/*). Toda rota exige login (Supabase Auth + membro de uma casa)
e só enxerga a casa do usuário logado (sessão de `tenant_factory`).

Dinheiro sai como string decimal ("1234.50") pra não perder centavo no JSON;
datas em ISO; mês como "AAAA-MM".
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload, sessionmaker

from app import consumo, fuel, periods, spending
from app.config import get_settings
from app.db import get_session_factory, session_scope
from app.invest.engine import PolicyError
from app.invest.web import current_policy, goals_view, market, outside_positions, portfolio_view
from app.models import Receipt
from app.rag import embeddings
from app.receipt_flow import Outcome, ReceiptFlow, delete_receipt, get_receipt, remove_image
from app.services.extractor import GeminiExtractor
from app.services.storage import ReceiptStorage, StorageError
from app.tenant import system_factory, tenant_factory
from app.web_auth import AuthError, SupabaseAuth, WebUser, household_lookup

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 4_400_000  # o Vercel corta o corpo da função em 4,5 MB
UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif", "application/pdf"}


# ------------------------------------------------------------------ dependências
@lru_cache(maxsize=1)
def get_auth() -> SupabaseAuth:
    s = get_settings()
    members = household_lookup(system_factory(get_session_factory(s.database_url)))
    return SupabaseAuth(s.supabase_url, s.supabase_service_key, members)


def current_user(authorization: Optional[str] = Header(None)) -> WebUser:
    token = (authorization or "").removeprefix("Bearer ").strip()
    try:
        return get_auth().verify(token)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


def get_sessions(user: WebUser = Depends(current_user)) -> sessionmaker:
    """Sessões presas à casa do usuário: dado de outra casa não aparece nem muda."""
    return tenant_factory(get_session_factory(get_settings().database_url), user.household_id)


@lru_cache(maxsize=1)
def get_storage() -> ReceiptStorage:
    s = get_settings()
    return ReceiptStorage(s.supabase_url, s.supabase_service_key, s.storage_bucket)


def get_extractor() -> GeminiExtractor:
    s = get_settings()
    return GeminiExtractor(s.gemini_api_key, s.gemini_models)


def get_flow(
    user: WebUser = Depends(current_user),
    sessions: sessionmaker = Depends(get_sessions),
    extractor: GeminiExtractor = Depends(get_extractor),
    storage: ReceiptStorage = Depends(get_storage),
) -> ReceiptFlow:
    s = get_settings()
    return ReceiptFlow(s, extractor, storage, sessions, user.household_id, embeddings.from_settings(s))


def today() -> date:
    return datetime.now(ZoneInfo(get_settings().timezone)).date()


router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


# ------------------------------------------------------------------ json
@lru_cache(maxsize=1)
def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def to_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"{value:.2f}" if value == value.quantize(Decimal("0.01")) else format(value.normalize(), "f")
    if isinstance(value, datetime):
        # o Postgres devolve em UTC; o site mostra a data/hora no fuso do app
        return (value.astimezone(_tz()) if value.tzinfo else value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(v) for v in value]
    return value


def ok(data: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(to_json(data), status_code=status)


def month_param(month: Optional[str]) -> date:
    try:
        return periods.parse_month(month, today=today())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


# ------------------------------------------------------------------ me
@router.get("/me")
def me(user: WebUser = Depends(current_user)):
    return ok({"email": user.email})


# ------------------------------------------------------------------ notas
class ReceiptPatch(BaseModel):
    category: str


class ResolveIn(BaseModel):
    action: str  # total | sum | discard


def receipt_detail(r: Receipt, storage: ReceiptStorage) -> dict[str, Any]:
    image_url = None
    if r.image_path and storage.configured:
        try:
            image_url = storage.signed_url(r.image_path, expires_in=600)
        except (StorageError, Exception):  # noqa: BLE001 — sem foto a nota continua legível
            logger.warning("não consegui assinar a foto da nota %s", r.id)
    return {
        **spending.receipt_summary(r),
        "store_cnpj": r.store.cnpj if r.store else None,
        "store_address": r.store.address if r.store else None,
        "items_sum": r.items_sum,
        "discount_amount": r.discount_amount,
        "payment_method": r.payment_method,
        "confirmation_mode": r.confirmation_mode,
        "image_url": image_url,
        "is_pdf": bool(r.image_path and r.image_path.endswith(".pdf")),
        "items": [
            {"id": str(i.id), "line_number": i.line_number, "name": i.product_name, "key": i.normalized_name,
             "code": i.product_code, "quantity": Decimal(i.quantity).normalize(), "unit": i.unit,
             "unit_price": i.unit_price, "total_price": i.total_price, "discount": i.discount}
            for i in r.items
        ],
    }


@router.get("/receipts")
def list_receipts(month: Optional[str] = None, sessions: sessionmaker = Depends(get_sessions)):
    m = month_param(month)
    tz = get_settings().timezone
    with session_scope(sessions) as s:
        rows = s.scalars(
            select(Receipt)
            .options(selectinload(Receipt.store), selectinload(Receipt.items))
            .where(periods.receipts_in(m, tz))
            .order_by(Receipt.purchased_at.desc())
        ).all()
        total = s.scalar(select(func.coalesce(func.sum(Receipt.total_amount), 0)).where(periods.receipts_in(m, tz)))
        return ok({"month": m, "total": Decimal(total), "receipts": [spending.receipt_summary(r) for r in rows]})


@router.get("/receipts/{receipt_id}")
def get_receipt_detail(receipt_id: str, sessions: sessionmaker = Depends(get_sessions),
                       storage: ReceiptStorage = Depends(get_storage)):
    with session_scope(sessions) as s:
        r = get_receipt(s, receipt_id)
        if r is None:
            raise HTTPException(status_code=404, detail="nota não encontrada")
        return ok(receipt_detail(r, storage))


@router.patch("/receipts/{receipt_id}")
def patch_receipt(receipt_id: str, body: ReceiptPatch, sessions: sessionmaker = Depends(get_sessions),
                  storage: ReceiptStorage = Depends(get_storage)):
    with session_scope(sessions) as s:
        r = get_receipt(s, receipt_id)
        if r is None:
            raise HTTPException(status_code=404, detail="nota não encontrada")
        try:
            r.category = consumo.normalize_receipt_category(body.category)
        except ValueError as exc:
            raise bad_request(exc) from exc
        s.flush()
        return ok(spending.receipt_summary(r))


@router.delete("/receipts/{receipt_id}")
def remove_receipt(receipt_id: str, sessions: sessionmaker = Depends(get_sessions),
                   storage: ReceiptStorage = Depends(get_storage)):
    with session_scope(sessions) as s:
        path = delete_receipt(s, receipt_id)
    if path is None:
        raise HTTPException(status_code=404, detail="nota não encontrada")
    image_deleted = remove_image(storage, path)  # depois do commit: se o banco falhar, a foto fica
    return ok({"deleted": True, "image_deleted": image_deleted})


def outcome_json(out: Outcome) -> dict[str, Any]:
    data: dict[str, Any] = {"status": out.status, "error": out.error}
    if out.receipt is not None:
        data["receipt"] = spending.receipt_summary(out.receipt)
    if out.status == "pending" and out.extraction is not None and out.validation is not None:
        ex, v = out.extraction, out.validation
        data["pending"] = {
            "id": str(out.pending_id),
            "store": ex.display_store_name,
            "purchased_at": ex.purchased_at,
            "reason": v.reason,
            "total_amount": v.total_amount,
            "items_sum": v.items_sum,
            "difference": v.difference,
            "line_issues": v.line_issues,
            "items": [
                {"name": i.description, "quantity": i.quantity, "unit": i.unit, "unit_price": i.unit_price,
                 "total_price": i.total_price, "discount": i.discount}
                for i in ex.items
            ],
        }
    if out.extraction is not None:
        data["warnings"] = list(out.extraction.warnings)
    data["line_issues"] = out.line_issues
    return data


@router.post("/receipts/upload")
async def upload_receipt(request: Request, flow: ReceiptFlow = Depends(get_flow)):
    mime = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if mime not in UPLOAD_TYPES:
        raise HTTPException(status_code=415, detail="envie a nota como foto (JPG/PNG) ou PDF")
    raw = await request.body()
    if not raw:
        raise HTTPException(status_code=422, detail="arquivo vazio")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="arquivo grande demais (máx. 4 MB)")
    # Gemini + Storage são síncronos: roda fora do event loop
    out = await run_in_threadpool(flow.process, raw, mime, datetime.now(timezone.utc), None)
    return ok(outcome_json(out), status=201 if out.status == "saved" else 200)


@router.post("/receipts/pending/{pending_id}")
def resolve_pending(pending_id: str, body: ResolveIn, flow: ReceiptFlow = Depends(get_flow)):
    try:
        out = flow.resolve(pending_id, body.action, chat_id=None)
    except ValueError as exc:
        raise bad_request(exc) from exc
    if out.status == "not_found":
        raise HTTPException(status_code=404, detail="pendência não encontrada")
    return ok(outcome_json(out))


# ------------------------------------------------------------------ gastos por mercado / produto
@router.get("/stores")
def get_stores(month: Optional[str] = None, category: Optional[str] = None,
               sessions: sessionmaker = Depends(get_sessions)):
    m = month_param(month)
    with session_scope(sessions) as s:
        return ok(spending.stores_in_month(s, m, get_settings().timezone, category=category))


@router.get("/products")
def get_products(month: Optional[str] = None, q: Optional[str] = None, category: Optional[str] = None,
                 sessions: sessionmaker = Depends(get_sessions)):
    m = month_param(month)
    with session_scope(sessions) as s:
        return ok(spending.products_in_month(s, m, get_settings().timezone, q=q, category=category))


@router.get("/products/history")
def get_product_history(key: str, sessions: sessionmaker = Depends(get_sessions)):
    with session_scope(sessions) as s:
        return ok(spending.product_history(s, key, get_settings().timezone, today=today()))


# ------------------------------------------------------------------ consumo (mercado + combustível)
class FuelIn(BaseModel):
    text: str  # "abasteci 40L a 6,19 no Shell Centro"


@router.get("/consumo")
def get_consumo(period: str = "mes", ref: Optional[str] = None, sessions: sessionmaker = Depends(get_sessions)):
    try:
        day = date.fromisoformat(ref) if ref else today()
        with session_scope(sessions) as s:
            return ok(consumo.spending_summary(s, period, day, get_settings().timezone))
    except ValueError as exc:
        raise bad_request(exc) from exc


@router.get("/fuel")
def get_fuel(months: int = Query(12, ge=1, le=60), sessions: sessionmaker = Depends(get_sessions)):
    since = periods.shift_month(periods.month_start(today()), -(months - 1))
    with session_scope(sessions) as s:
        return ok(consumo.fuel_summary(s, since=since))


@router.post("/fuel")
def post_fuel(body: FuelIn, sessions: sessionmaker = Depends(get_sessions)):
    data = fuel.parse_fuel_text(body.text, today())
    if data is None:
        raise HTTPException(status_code=422, detail="não entendi; ex.: abasteci 40L a 6,19")
    with session_scope(sessions) as s:
        fill = fuel.create_from_text(s, data)
        return ok(consumo.fillup_dict(fill), status=201)


@router.delete("/fuel/{fillup_id}")
def delete_fuel(fillup_id: str, sessions: sessionmaker = Depends(get_sessions)):
    with session_scope(sessions) as s:
        if not fuel.delete_typed(s, fillup_id):
            raise HTTPException(status_code=404, detail="abastecimento não encontrado (os da foto saem com a nota)")
    return ok({"deleted": True})


# ------------------------------------------------------------------ carteira
@router.get("/portfolio")
def get_portfolio(sessions: sessionmaker = Depends(get_sessions)):
    with session_scope(sessions) as s:
        try:
            policy, _, latest = current_policy(s)
        except PolicyError as exc:
            return ok({"error": str(exc)}, status=409)
        _, prices, usd = market(s)
        return ok(portfolio_view(policy, outside_positions(s, prices, usd), latest))


@router.get("/goals")
def get_goals(sessions: sessionmaker = Depends(get_sessions)):
    with session_scope(sessions) as s:
        try:
            policy, _, _ = current_policy(s)
        except PolicyError as exc:
            return ok({"error": str(exc)}, status=409)
        return ok(goals_view(policy, today()))

