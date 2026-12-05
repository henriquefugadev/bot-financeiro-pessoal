"""Conexão com o Postgres.

Em serverless cada instância pode morrer a qualquer momento, então não
mantemos pool próprio (NullPool): quem faz o pool é o pooler do Supabase.
Use a connection string do *Transaction pooler* (porta 6543) — o host direto
db.<projeto>.supabase.co é só IPv6 e o Vercel não alcança.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from app import tenant

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker] = None


def build_engine(url: str) -> Engine:
    if not url:
        raise RuntimeError("DATABASE_URL não configurada")
    if url.startswith("sqlite"):
        return create_engine(
            url, connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
    return create_engine(
        url,
        poolclass=NullPool,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10, "application_name": "finance-bot"},
        future=True,
    )


def configure(url: str) -> sessionmaker:
    global _engine, _session_factory
    _engine = build_engine(url)
    tenant.install()  # idempotente: configure() pode rodar mais de uma vez
    _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _session_factory


def get_session_factory(url: str) -> sessionmaker:
    if _session_factory is None:
        return configure(url)
    return _session_factory


@contextmanager
def session_scope(factory: sessionmaker) -> Iterator[Session]:
    session: Session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
