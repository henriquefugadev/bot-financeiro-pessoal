"""Configuração dos testes.

Por padrão usa SQLite em memória. Pra testar contra Postgres de verdade
(inclusive o SQL da migração), rode com:
    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/db pytest
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

TEST_DB = os.environ.get("TEST_DATABASE_URL", "sqlite://")

# Precisa vir antes de importar app.*: o .env do dev nunca deve vazar pros testes.
os.environ.update(
    {
        "TELEGRAM_TOKEN": "123:TEST",
        "TELEGRAM_SECRET_TOKEN": "segredo-de-teste",
        "ALLOWED_CHAT_IDS": "111",
        "GEMINI_API_KEY": "gemini-test",
        "GEMINI_MODELS": "modelo-a,modelo-b",
        "DATABASE_URL": TEST_DB,
        "SUPABASE_URL": "https://exemplo.supabase.co/rest/v1/",
        "SUPABASE_SERVICE_KEY": "sb_secret_test",
        "CRON_SECRET": "cron-test",
        "APP_TIMEZONE": "America/Sao_Paulo",
    }
)

from sqlalchemy import inspect, text  # noqa: E402

from app import db  # noqa: E402
from app.tenant import system_factory, tenant_factory  # noqa: E402
from app.backup_manifest import ALL_TABLES  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.models import FAMILY_HOUSEHOLD_ID, Base, Household  # noqa: E402
from app.schemas import ReceiptExtraction  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
TABLES = ALL_TABLES
MIGRATIONS = [
    "001_fase1_schema.sql", "002_investimentos.sql", "003_fluxo_caixa.sql", "004_casas.sql", "005_consumo_rag.sql",
]
# casa B dos testes de isolamento (a casa A é a da família)
HOUSEHOLD_B_ID = uuid.UUID("00000000-0000-0000-0000-0000000000b2")


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def nota1() -> dict:
    return load_fixture("nota1_exemplo.json")


@pytest.fixture
def nota2() -> dict:
    return load_fixture("nota2_exemplo.json")


@pytest.fixture
def extraction1(nota1) -> ReceiptExtraction:
    return ReceiptExtraction.model_validate(nota1)


@pytest.fixture(scope="session")
def session_factory():
    get_settings.cache_clear()
    factory = db.configure(get_settings().database_url)
    engine = factory.kw["bind"]
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("drop table if exists " + ", ".join(TABLES) + " cascade"))
            for name in MIGRATIONS:
                conn.exec_driver_sql((ROOT / "db" / "migrations" / name).read_text(encoding="utf-8"))
    else:
        Base.metadata.create_all(engine)
    return factory


@pytest.fixture
def clean_db(session_factory):
    """Banco vazio (inclusive sem casas) a cada teste."""
    engine = session_factory.kw["bind"]
    existing = set(inspect(engine).get_table_names())  # no SQLite as tabelas de caixa (003) não existem
    with engine.begin() as conn:
        for table in TABLES:
            if table in existing:
                conn.execute(text(f"delete from {table}"))
    return session_factory


@pytest.fixture
def system_sessions(clean_db):
    """Sessões de sistema: enxergam todas as casas."""
    return system_factory(clean_db)


@pytest.fixture
def household_a(system_sessions):
    """Casa A = casa da família (o id fixo da 004)."""
    with system_sessions() as s:
        s.add(Household(id=FAMILY_HOUSEHOLD_ID, name="Família", billing_status="courtesy",
                        modules={"investments": True}))
        s.commit()
    return FAMILY_HOUSEHOLD_ID


@pytest.fixture
def household_b(system_sessions):
    with system_sessions() as s:
        s.add(Household(id=HOUSEHOLD_B_ID, name="Casa B"))
        s.commit()
    return HOUSEHOLD_B_ID


@pytest.fixture
def sessions(clean_db, household_a):
    """Sessões da casa A: os testes antigos rodam "como a família"."""
    return tenant_factory(clean_db, household_a)


@pytest.fixture
def sessions_b(clean_db, household_b):
    return tenant_factory(clean_db, household_b)
