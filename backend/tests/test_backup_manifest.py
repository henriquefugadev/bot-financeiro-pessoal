from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import httpx

from app.backup_manifest import build_manifest, diff_manifests, list_storage_objects
from app.models import Receipt
from app.services.storage import ReceiptStorage


def _nota(valor: str, mes: int) -> Receipt:
    return Receipt(
        purchased_at=datetime(2026, mes, 10, 12, 0, tzinfo=timezone.utc), total_amount=Decimal(valor)
    )


def test_manifest_counts_and_month_totals(sessions, sessions_b, system_sessions):
    with sessions() as s:
        s.add_all([_nota("10.00", 3), _nota("5.50", 3)])
        s.commit()
    with sessions_b() as s:  # o backup cobre todas as casas
        s.add(_nota("3.00", 4))
        s.commit()
    with system_sessions() as s:
        manifest = build_manifest(s)
    assert manifest["tables"]["receipts"] == 3
    assert manifest["tables"]["households"] == 2
    assert manifest["receipts_by_month"] == {"2026-03": "15.50", "2026-04": "3.00"}
    assert manifest["receipt_images"] == 0


def test_diff_manifests_reports_mismatch():
    a = {"tables": {"receipts": 3}, "receipts_by_month": {}, "receipt_images": 0}
    b = {"tables": {"receipts": 2}, "receipts_by_month": {}, "receipt_images": 0}
    diffs = diff_manifests(a, b)
    assert len(diffs) == 1 and "receipts" in diffs[0] and "3" in diffs[0] and "2" in diffs[0]
    assert diff_manifests(a, a) == []


def test_list_storage_objects_walks_folders_and_pages():
    arquivos = [{"name": f"{i:04d}.jpg", "id": f"id{i}"} for i in range(1001)]

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        prefix, offset = body["prefix"], body["offset"]
        assert body["limit"] == 1000
        if prefix == "":
            return httpx.Response(200, json=[{"name": "2026", "id": None}])
        if prefix == "2026/":
            return httpx.Response(200, json=[{"name": "03", "id": None}])
        assert prefix == "2026/03/"
        return httpx.Response(200, json=arquivos[offset : offset + 1000])

    storage = ReceiptStorage(
        "https://x.supabase.co", "k", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    paths = list_storage_objects(storage)
    assert len(paths) == 1001
    assert paths[0] == "2026/03/0000.jpg" and paths[-1] == "2026/03/1000.jpg"


def test_manifest_skips_tables_that_do_not_exist_yet():
    """Produção antes da 004 não tem households/household_members: o manifesto não pode quebrar."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base
    from app.tenant import system_factory

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("drop table household_members"))
    with system_factory(sessionmaker(bind=engine))() as s:
        manifest = build_manifest(s)
    # no SQLite as tabelas de caixa (003, desativadas) também não existem: o models.py não tem mais
    archived = {"cash_entries", "cash_recurring"}
    assert [t for t in manifest["absent_tables"] if t not in archived] == ["household_members"]
    assert "household_members" not in manifest["tables"]
    assert manifest["tables"]["households"] == 0


def test_diff_pre_and_post_004_only_reports_new_tables():
    pre = {
        "tables": {"receipts": 3, "stores": 1},
        "absent_tables": ["household_members", "households"],
        "receipts_by_month": {"2026-03": "15.50"},
        "receipt_images": 2,
    }
    post = {
        "tables": {"receipts": 3, "stores": 1, "households": 1, "household_members": 2},
        "absent_tables": [],
        "receipts_by_month": {"2026-03": "15.50"},
        "receipt_images": 2,
    }
    diffs = diff_manifests(pre, post)
    assert len(diffs) == 2
    assert all(d.startswith("tabela só de um lado:") for d in diffs)
    assert any("households" in d and "household_members" not in d for d in diffs)


def test_restore_stderr_benign_errors_are_warnings():
    from app.backup_manifest import classify_restore_stderr

    stderr = (
        "pg_restore: error: could not execute query: ERROR:  role \"supabase_admin\" does not exist\n"
        "Command was: ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin ...\n"
        "pg_restore: error: could not execute query: ERROR:  schema \"public\" already exists\n"
        "Command was: CREATE SCHEMA public;\n"
        "pg_restore: error: could not execute query: ERROR:  extension \"pg_graphql\" is not available\n"
        "pg_restore: warning: errors ignored on restore: 3\n"
    )
    benign, serious = classify_restore_stderr(stderr)
    assert len(benign) == 3
    assert serious == []


def test_restore_stderr_real_errors_fail():
    from app.backup_manifest import classify_restore_stderr

    stderr = (
        "pg_restore: error: could not execute query: ERROR:  schema \"public\" already exists\n"
        "pg_restore: error: COPY failed for table \"receipts\": ERROR:  invalid input syntax\n"
        "pg_restore: warning: errors ignored on restore: 2\n"
    )
    benign, serious = classify_restore_stderr(stderr)
    assert len(benign) == 1
    assert len(serious) == 1 and "COPY failed" in serious[0]


def test_restore_stderr_without_error_lines_is_serious():
    """Saída não-zero sem linha de erro reconhecível: não dá pra afirmar que foi benigno."""
    from app.backup_manifest import classify_restore_stderr

    benign, serious = classify_restore_stderr("pg_restore: [archiver] input file is too short\n")
    assert benign == [] and len(serious) == 1
