"""Manifesto do backup: contagens e totais que permitem conferir um restore.

`build_manifest` roda tanto contra o banco de produção (na hora do backup) quanto
contra o Postgres temporário do `backup_verify.py`; `diff_manifests` compara os dois.
"""
from __future__ import annotations

import re
from datetime import timezone
from decimal import Decimal

from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.models import Receipt
from app.services.storage import ReceiptStorage, StorageError

# Filhas antes das mães (a ordem serve também pra limpar os testes).
ALL_TABLES = [
    # fluxo de caixa (003): desativado em dez/2026, as tabelas ficam como arquivo morto
    "cash_entries", "cash_recurring",
    # consumo e RAG (005)
    "fuel_fillups", "product_embeddings",
    "receipt_items", "pending_receipts", "receipts", "stores", "processed_updates",
    # investimentos (002): filhas antes das mães
    "inv_transactions", "inv_imports", "inv_suggestions", "inv_prices", "inv_market_series", "inv_holdings",
    "inv_goal_class_targets", "inv_goals", "inv_assets", "inv_accounts", "inv_members", "inv_settings",
    # casas (004): por último, todas as tabelas acima apontam pra households
    "household_members", "households",
]

PAGE_SIZE = 1000

# Erros do pg_restore esperados ao restaurar um dump do Supabase num Postgres puro.
BENIGN_RESTORE_ERRORS = [
    re.compile(r'role ".*" does not exist'),
    re.compile(r'schema "public" already exists'),
    re.compile(r"extension", re.IGNORECASE),
]


def _table_exists(session: Session, name: str) -> bool:
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        return session.execute(text("select to_regclass(:name)"), {"name": name}).scalar() is not None
    return inspect(bind).has_table(name)


def build_manifest(session: Session) -> dict:
    """Contagens por tabela, totais de notas por mês e quantas notas têm foto.

    Tabelas de ALL_TABLES que ainda não existem (ex.: produção antes da 004 não tem
    households/household_members) ficam de fora e vão para `absent_tables`.
    """
    tables: dict[str, int] = {}
    absent: list[str] = []
    for name in sorted(ALL_TABLES):
        if not _table_exists(session, name):
            absent.append(name)
            continue
        tables[name] = session.execute(text(f"select count(*) from {name}")).scalar_one()
    months: dict[str, Decimal] = {}
    rows = session.execute(select(Receipt.purchased_at, Receipt.total_amount)).all()
    for purchased_at, total in rows:
        if purchased_at.tzinfo is not None:  # sempre em UTC, pra não depender do fuso da sessão
            purchased_at = purchased_at.astimezone(timezone.utc)
        key = purchased_at.strftime("%Y-%m")
        months[key] = months.get(key, Decimal("0")) + Decimal(total)
    images = session.execute(
        select(func.count()).select_from(Receipt).where(Receipt.image_path.is_not(None))
    ).scalar_one()
    return {
        "tables": tables,
        "absent_tables": absent,
        "receipts_by_month": {k: f"{months[k]:.2f}" for k in sorted(months)},
        "receipt_images": images,
    }


def diff_manifests(a: dict, b: dict) -> list[str]:
    """Diferenças legíveis entre dois manifestos (a = origem, b = restaurado). Vazia quando batem.

    Tabela que só existe de um lado (ex.: households antes/depois da 004) não é divergência
    de contagem: vira uma linha informativa "tabela só de um lado: ...".
    """
    out: list[str] = []
    ta, tb = a.get("tables", {}), b.get("tables", {})
    for key in sorted(set(ta) | set(tb)):
        if key not in ta or key not in tb:
            out.append(f"tabela só de um lado: {key} (origem={ta.get(key, 'ausente')} "
                       f"restaurado={tb.get(key, 'ausente')})")
        elif ta[key] != tb[key]:
            out.append(f"{key}: origem={ta[key]} restaurado={tb[key]}")
    ma, mb = a.get("receipts_by_month", {}), b.get("receipts_by_month", {})
    for key in sorted(set(ma) | set(mb)):
        if ma.get(key) != mb.get(key):
            out.append(f"receipts_by_month[{key}]: origem={ma.get(key)} restaurado={mb.get(key)}")
    if a.get("receipt_images") != b.get("receipt_images"):
        out.append(f"receipt_images: origem={a.get('receipt_images')} restaurado={b.get('receipt_images')}")
    return out


def classify_restore_stderr(stderr: str) -> tuple[list[str], list[str]]:
    """Separa as linhas de erro do pg_restore em (benignas, graves).

    Benigna = bate com BENIGN_RESTORE_ERRORS (papéis/extensões do Supabase que não existem
    no Postgres temporário). Saída sem nenhuma linha de erro reconhecível conta como grave:
    sem saber o que houve, não dá pra chamar de inofensivo.
    """
    benign: list[str] = []
    serious: list[str] = []
    lines = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
    for line in lines:
        lower = line.lower()
        if "error" not in lower or "errors ignored on restore" in lower:
            continue
        if any(p.search(line) for p in BENIGN_RESTORE_ERRORS):
            benign.append(line)
        else:
            serious.append(line)
    if not benign and not serious:
        serious = [ln for ln in lines if "warning:" not in ln.lower()] or ["pg_restore falhou sem mensagem"]
    return benign, serious


def list_storage_objects(storage: ReceiptStorage, prefix: str = "") -> list[str]:
    """Todos os caminhos de arquivos do bucket, recursivo e paginado (item com id nulo é pasta)."""
    url = f"{storage.base}/storage/v1/object/list/{storage.bucket}"
    paths: list[str] = []
    offset = 0
    while True:
        body = {"prefix": prefix, "limit": PAGE_SIZE, "offset": offset}
        try:
            resp = storage.client.post(url, json=body, headers=storage._headers())
        except Exception as exc:  # httpx.HTTPError e afins
            raise StorageError(f"falha de rede ao listar o bucket: {exc}") from exc
        if resp.status_code >= 300:
            raise StorageError(f"listagem recusada: HTTP {resp.status_code} {resp.text[:300]}")
        items = resp.json()
        for item in items:
            full = f"{prefix}{item['name']}"
            if item.get("id") is None:
                paths.extend(list_storage_objects(storage, prefix=f"{full}/"))
            else:
                paths.append(full)
        if len(items) < PAGE_SIZE:
            return paths
        offset += PAGE_SIZE
