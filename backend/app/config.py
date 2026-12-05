"""Configuração central, lida das variáveis de ambiente.

Localmente as variáveis vêm do `.env` na raiz do repositório (e, por
compatibilidade, de `backend/.env`). No Vercel elas vêm do painel do projeto.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[2]

try:  # python-dotenv é opcional em produção
    from dotenv import load_dotenv

    load_dotenv(ROOT_DIR / ".env")
    load_dotenv(ROOT_DIR / "backend" / ".env")
except ImportError:  # pragma: no cover
    pass


DEFAULT_GEMINI_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash-lite")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _parse_chat_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            logger.warning("ALLOWED_CHAT_IDS: valor ignorado (não é número): %r", part)
    return frozenset(ids)


def normalize_supabase_url(url: str) -> str:
    """Aceita a URL do projeto com ou sem `/rest/v1/` no final."""
    url = url.strip().rstrip("/")
    for suffix in ("/rest/v1", "/storage/v1"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def normalize_database_url(url: str) -> str:
    """Força o driver psycopg2 em URLs `postgres://` / `postgresql://`."""
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    telegram_secret_token: str
    allowed_chat_ids: frozenset[int]
    gemini_api_key: str
    gemini_models: tuple[str, ...]
    database_url: str
    supabase_url: str
    supabase_service_key: str
    storage_bucket: str
    cron_secret: str
    brapi_token: str
    sum_tolerance: Decimal
    timezone: str
    # outros projetos Supabase (ex.: dev/staging) que o cron diário toca pra não pausarem
    keepalive_database_urls: tuple[str, ...] = ()
    gemini_embedding_model: str = "gemini-embedding-001"

    def is_chat_allowed(self, chat_id: int) -> bool:
        return chat_id in self.allowed_chat_ids


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    service_key = _env("SUPABASE_SERVICE_KEY") or _env("SUPABASE_SECRET_KEY") or _env("SUPABASE_KEY")
    if service_key.startswith("sb_publishable_"):
        logger.warning(
            "A chave do Supabase configurada é a PUBLISHABLE. O backend precisa da "
            "SECRET key (sb_secret_...) em SUPABASE_SERVICE_KEY para subir imagens no Storage."
        )

    models = tuple(m.strip() for m in _env("GEMINI_MODELS").split(",") if m.strip())

    # Ainda lida por um ciclo só pra avisar: quem entra no site agora é quem está em household_members.
    if _env("WEB_ALLOWED_EMAILS"):
        logger.warning("WEB_ALLOWED_EMAILS foi ignorada: o acesso ao site agora vem de household_members")

    return Settings(
        telegram_token=_env("TELEGRAM_TOKEN"),
        telegram_secret_token=_env("TELEGRAM_SECRET_TOKEN"),
        allowed_chat_ids=_parse_chat_ids(_env("ALLOWED_CHAT_IDS")),
        gemini_api_key=_env("GEMINI_API_KEY"),
        gemini_models=models or DEFAULT_GEMINI_MODELS,
        database_url=normalize_database_url(_env("DATABASE_URL")),
        supabase_url=normalize_supabase_url(_env("SUPABASE_URL")),
        supabase_service_key=service_key,
        storage_bucket=_env("SUPABASE_BUCKET", "receipts"),
        cron_secret=_env("CRON_SECRET"),
        brapi_token=_env("BRAPI_TOKEN"),
        sum_tolerance=Decimal(_env("SUM_TOLERANCE", "0.05")),
        timezone=_env("APP_TIMEZONE", "America/Sao_Paulo"),
        gemini_embedding_model=_env("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
        keepalive_database_urls=tuple(
            normalize_database_url(u) for u in _env("KEEPALIVE_DATABASE_URLS").split(",") if u.strip()
        ),
    )
