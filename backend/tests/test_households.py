"""Casas (households): unicidades por casa e migração dos dados da família (004)."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import yaml
from sqlalchemy import func, select, text

from app import repository
from app.db import session_scope
from app.invest import repository as inv_repo
from app.models import FAMILY_HOUSEHOLD_ID, Receipt, Store

from .conftest import MIGRATIONS, ROOT, TABLES, TEST_DB

PURCHASED_AT = datetime(2026, 10, 9, 18, 30, tzinfo=timezone.utc)


def _save(session, extraction):
    return repository.save_receipt(
        session, extraction, purchased_at=PURCHASED_AT, items_sum=Decimal(str(extraction.total_amount)),
        total_amount=Decimal(str(extraction.total_amount)), confirmation_mode="auto", image_path=None,
        chat_id=111, model="m", raw=None,
    )


def test_same_access_key_in_two_households(sessions, sessions_b, system_sessions, extraction1):
    assert extraction1.access_key
    with session_scope(sessions) as s:
        _save(s, extraction1)
    with session_scope(sessions_b) as s:
        _save(s, extraction1)
    with session_scope(system_sessions) as s:
        assert s.scalar(select(func.count()).select_from(Receipt)) == 2


def test_duplicate_access_key_same_household_detected(sessions, sessions_b, extraction1):
    with session_scope(sessions) as s:
        saved_id = _save(s, extraction1).id
    with session_scope(sessions) as s:
        found = repository.find_duplicate(s, extraction1, PURCHASED_AT)
        assert found is not None and found.id == saved_id
    with session_scope(sessions_b) as s:
        assert repository.find_duplicate(s, extraction1, PURCHASED_AT) is None


def test_same_cnpj_creates_store_per_household(sessions, sessions_b, system_sessions, extraction1):
    assert extraction1.cnpj
    with session_scope(sessions) as s:
        a = repository.find_or_create_store(s, extraction1).id
    with session_scope(sessions_b) as s:
        b = repository.find_or_create_store(s, extraction1).id
    assert a != b
    with session_scope(system_sessions) as s:
        assert s.scalar(select(func.count()).select_from(Store)) == 2


def test_inv_setting_per_household(sessions, sessions_b):
    example = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    other = copy.deepcopy(example)
    other["gasto_mensal"] = 9999
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    with session_scope(sessions_b) as s:
        inv_repo.upsert_policy(s, other, with_positions=True)
    with session_scope(sessions) as s:
        assert inv_repo._setting(s, "gasto_mensal") == str(example["gasto_mensal"])
    with session_scope(sessions_b) as s:
        assert inv_repo._setting(s, "gasto_mensal") == "9999"


TENANT_TABLES = [
    "stores", "receipts", "receipt_items", "pending_receipts",
    "cash_recurring", "cash_entries",
    "inv_members", "inv_accounts", "inv_settings", "inv_goals", "inv_goal_class_targets",
    "inv_holdings", "inv_suggestions", "inv_imports", "inv_transactions",
]


# migrações antes e depois da 004 (a 005 depende das casas)
BEFORE_004 = MIGRATIONS[: MIGRATIONS.index("004_casas.sql")]
AFTER_004 = MIGRATIONS[MIGRATIONS.index("004_casas.sql") + 1:]


def _apply_after_004(engine) -> None:
    """Deixa o banco dos testes no esquema atual depois de mexer na 004."""
    with engine.connect() as conn:
        for name in AFTER_004:
            conn.exec_driver_sql((ROOT / "db" / "migrations" / name).read_text(encoding="utf-8"))
        conn.commit()


@pytest.mark.skipif(not TEST_DB.startswith("postgresql"), reason="só Postgres: aplica o SQL das migrações")
def test_migration_backfills_family(session_factory):
    engine = session_factory.kw["bind"]
    migrations = ROOT / "db" / "migrations"
    with engine.begin() as conn:
        conn.execute(text("drop table if exists " + ", ".join(TABLES) + " cascade"))
        for name in BEFORE_004:
            conn.exec_driver_sql((migrations / name).read_text(encoding="utf-8"))
        store_id = conn.execute(
            text("insert into stores (cnpj, name) values ('12345678000199', 'Mercado') returning id")
        ).scalar_one()
        conn.execute(
            text("insert into receipts (store_id, purchased_at, total_amount, access_key) "
                 "values (:s, now(), 10.00, 'chave')"),
            {"s": store_id},
        )
        conn.execute(
            text("insert into cash_entries (kind, category, amount, occurred_on) "
                 "values ('saida', 'Casa', 5.00, current_date)")
        )
    # a 004 abre e fecha a própria transação; rodar duas vezes prova que é idempotente
    # e, como termina com a guarda das unicidades globais, que a guarda passa
    for _ in range(2):
        with engine.connect() as conn:
            conn.exec_driver_sql((migrations / "004_casas.sql").read_text(encoding="utf-8"))
            conn.commit()
    _apply_after_004(engine)
    with engine.connect() as conn:
        for table in ("stores", "receipts", "cash_entries"):
            hids = conn.execute(text(f"select distinct household_id from {table}")).scalars().all()
            assert hids == [FAMILY_HOUSEHOLD_ID], table
        for table in TENANT_TABLES:
            nulls = conn.execute(text(f"select count(*) from {table} where household_id is null")).scalar_one()
            assert nulls == 0, table
        status, modules = conn.execute(
            text("select billing_status, modules from households where id = :id"), {"id": FAMILY_HOUSEHOLD_ID}
        ).one()
    assert status == "courtesy"
    assert modules == {"investments": True}


GLOBAL_UNIQUES = {
    "stores": "stores_cnpj_key",
    "receipts": "receipts_access_key_key",
    "inv_members": "inv_members_telegram_chat_id_key",
    "inv_accounts": "inv_accounts_name_key",
    "inv_goals": "inv_goals_code_key",
    "inv_transactions": "inv_transactions_external_ref_key",
    "inv_settings": "inv_settings_pkey",
}


@pytest.mark.skipif(not TEST_DB.startswith("postgresql"), reason="só Postgres: aplica o SQL das migrações")
def test_migration_004_down_restores_global_uniques(session_factory):
    engine = session_factory.kw["bind"]
    migrations = ROOT / "db" / "migrations"
    with engine.begin() as conn:
        conn.execute(text("drop table if exists " + ", ".join(TABLES) + " cascade"))
        for name in BEFORE_004:
            conn.exec_driver_sql((migrations / name).read_text(encoding="utf-8"))
    try:
        with engine.connect() as conn:  # 004 e 004_down abrem e fecham a própria transação
            conn.exec_driver_sql((migrations / "004_casas.sql").read_text(encoding="utf-8"))
            conn.commit()
            conn.exec_driver_sql((migrations / "004_down.sql").read_text(encoding="utf-8"))
            conn.commit()
        with engine.connect() as conn:
            for table, constraint in GLOBAL_UNIQUES.items():
                cols = conn.execute(
                    text("select array_agg(a.attname::text order by a.attname) from pg_constraint c "
                         "join pg_attribute a on a.attrelid = c.conrelid and a.attnum = any(c.conkey) "
                         "where c.conrelid = to_regclass(:t) and c.conname = :c"),
                    {"t": table, "c": constraint},
                ).scalar()
                assert cols is not None and len(cols) == 1, (table, constraint, cols)
            assert conn.execute(text("select to_regclass('households')")).scalar() is None
            assert conn.execute(text("select to_regclass('household_members')")).scalar() is None
            leftover = conn.execute(
                text("select count(*) from information_schema.columns "
                     "where table_schema = 'public' and column_name = 'household_id'")
            ).scalar_one()
            assert leftover == 0
    finally:
        # deixa o banco dos testes no esquema atual (com a 004) pros testes seguintes
        with engine.connect() as conn:
            conn.exec_driver_sql((migrations / "004_casas.sql").read_text(encoding="utf-8"))
            conn.commit()
        _apply_after_004(engine)


@pytest.mark.skipif(not TEST_DB.startswith("postgresql"), reason="só Postgres: aplica o SQL das migrações")
def test_migration_004_guard_rejects_leftover_global_unique(clean_db):
    """Um índice único só em stores(cnpj), com nome que a 004 não conhece, faz a 004 falhar."""
    engine = clean_db.kw["bind"]  # banco vazio: o índice único não esbarra em CNPJ repetido
    sql = (ROOT / "db" / "migrations" / "004_casas.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text("create unique index stores_cnpj_legado on stores (cnpj)"))
    try:
        with engine.connect() as conn:
            with pytest.raises(Exception, match="unicidade global ainda existe em stores"):
                conn.exec_driver_sql(sql)
            conn.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text("drop index if exists stores_cnpj_legado"))
