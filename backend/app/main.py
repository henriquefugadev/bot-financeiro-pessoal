"""API HTTP (FastAPI) — roda como Python Function no Vercel.

Rotas:
  GET  /health             -> checagem simples
  GET  /cron/keep-alive    -> Vercel Cron diário: toca no banco (Supabase free pausa após 7 dias sem uso),
                              nos projetos de KEEPALIVE_DATABASE_URLS (dev/staging) e atualiza as
                              cotações velhas (o Hobby só roda cron 1×/dia)
  POST /webhook/telegram   -> updates do Telegram (WEBHOOK, sem polling)
  /api/*                   -> dashboard web (login obrigatório; ver app/web_api.py)
"""
from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from typing import Any, Optional

from fastapi import Body, FastAPI, Header, HTTPException
from sqlalchemy import func, select, text

from app import repository, web_api
from app.assistente.agent import GeminiAssistant
from app.bot import BotService
from app.config import get_settings
from app.db import build_engine, get_session_factory, session_scope
from app.invest.prices import default_providers, refresh_prices
from app.logging_setup import setup_logging
from app.rag import embeddings
from app.models import InvHolding, Receipt
from app.services.extractor import GeminiExtractor
from app.services.storage import ReceiptStorage
from app.telegram_api import TelegramAPI
from app.tenant import system_factory

setup_logging()
logger = logging.getLogger("app")

app = FastAPI(title="Bot financeiro pessoal", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(web_api.router)

CRON_PRICE_BUDGET_S = 8  # limite de função do Hobby; ~15 ativos levam ~3 s


def price_providers():
    return default_providers(get_settings().brapi_token)


@lru_cache(maxsize=1)
def get_bot() -> BotService:
    settings = get_settings()
    return BotService(
        settings=settings,
        telegram=TelegramAPI(settings.telegram_token),
        extractor=GeminiExtractor(settings.gemini_api_key, settings.gemini_models),
        storage=ReceiptStorage(settings.supabase_url, settings.supabase_service_key, settings.storage_bucket),
        session_factory=get_session_factory(settings.database_url),
        embedder=embeddings.from_settings(settings),
        assistant=GeminiAssistant(settings.gemini_api_key, settings.gemini_models) if settings.gemini_api_key else None,
    )


def ping_database(url: str) -> None:
    """Toca num banco que o app não usa (ex.: projeto dev/staging) só pra contar como atividade."""
    engine = build_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
            conn.execute(text("select current_timestamp"))
    finally:
        engine.dispose()


def _same_secret(given: Optional[str], expected: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


@app.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "config": {
            "telegram": bool(s.telegram_token),
            "webhook_secret": bool(s.telegram_secret_token),
            "allowed_chats": len(s.allowed_chat_ids),
            "gemini": bool(s.gemini_api_key),
            "gemini_models": list(s.gemini_models),
            "database": bool(s.database_url),
            "storage": bool(s.supabase_url and s.supabase_service_key),
            # cotações: brapi (B3) precisa de token; Yahoo, Mercado Bitcoin e BCB não usam chave
            "brapi": bool(s.brapi_token),
        },
    }


@app.get("/cron/keep-alive")
def keep_alive(authorization: Optional[str] = Header(None)) -> dict[str, Any]:
    s = get_settings()
    if s.cron_secret and not _same_secret(authorization, f"Bearer {s.cron_secret}"):
        raise HTTPException(status_code=401, detail="unauthorized")
    # cron de sistema: conta as linhas de todas as casas e as cotações são globais
    system = system_factory(get_session_factory(s.database_url))
    with session_scope(system) as session:
        # o Supabase pausa por falta de "atividade de usuário": lê tabelas de verdade, não só select 1
        receipts = session.scalar(select(func.count()).select_from(Receipt))
        holdings = session.scalar(select(func.count()).select_from(InvHolding))
        purged = repository.purge_old_updates(session)
    extra_ok, extra_failed = 0, []
    for i, url in enumerate(s.keepalive_database_urls, start=1):
        try:
            ping_database(url)
            extra_ok += 1
        except Exception:  # noqa: BLE001 — um projeto fora do ar não derruba o keep-alive
            logger.exception("keep-alive: banco extra #%d falhou", i)
            extra_failed.append(i)
    try:
        providers, bcb = price_providers()
        with session_scope(system) as session:
            r = refresh_prices(session, providers, bcb, budget_s=CRON_PRICE_BUDGET_S)
        prices = {"updated": r.updated, "failed": r.failed, "series": r.series_updated, "out_of_time": r.out_of_time}
    except Exception as exc:  # noqa: BLE001 — cotação nunca derruba o keep-alive
        logger.exception("atualização de cotações falhou")
        prices = {"error": type(exc).__name__}
    return {
        "status": "alive",
        "receipts": receipts,
        "holdings": holdings,
        "purged_updates": purged,
        "extra_databases": {"ok": extra_ok, "failed": extra_failed},
        "prices": prices,
    }


@app.post("/webhook/telegram")
def telegram_webhook(
    update: dict[str, Any] = Body(...),
    x_telegram_bot_api_secret_token: Optional[str] = Header(None),
) -> dict[str, str]:
    s = get_settings()
    if not s.telegram_secret_token:
        logger.error("TELEGRAM_SECRET_TOKEN não configurado: recusando webhook")
        raise HTTPException(status_code=503, detail="webhook secret not configured")
    if not _same_secret(x_telegram_bot_api_secret_token, s.telegram_secret_token):
        raise HTTPException(status_code=403, detail="forbidden")

    try:
        get_bot().handle_update(update)
    except Exception:  # noqa: BLE001 — responder 200 evita o Telegram reenviar o mesmo update em loop
        logger.exception("erro processando update %s", update.get("update_id"))
        _notify_failure(update)
    return {"status": "ok"}


def _notify_failure(update: dict[str, Any]) -> None:
    msg = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if chat_id is None or not get_settings().is_chat_allowed(chat_id):
        return
    try:
        get_bot().tg.send_message(chat_id, "😵 Deu um erro inesperado do meu lado. Tente de novo daqui a pouco.")
    except Exception:  # noqa: BLE001
        logger.exception("não consegui avisar o usuário sobre o erro")
