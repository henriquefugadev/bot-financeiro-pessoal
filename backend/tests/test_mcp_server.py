"""Servidor MCP: o cliente lista as ferramentas e chama, em processo (sem subprocesso nem rede).
Com Postgres: o usuário só-leitura (db/mcp_leitura.sql) lê a casa da família e não escreve."""
from __future__ import annotations

from datetime import date

import anyio
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

from app.assistente.tools import ToolContext, run_tool  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.demo import seed_demo, seed_demo_investments  # noqa: E402
from app.models import FuelFillup  # noqa: E402
from app.rag.embeddings import HashEmbedder  # noqa: E402
from app.rag.index import search_products  # noqa: E402
from app.tenant import tenant_factory  # noqa: E402
from mcp_server import server  # noqa: E402

from .conftest import ROOT, TEST_DB  # noqa: E402

TODAY = date(2026, 12, 5)


@pytest.fixture
def demo(clean_db, monkeypatch):
    emb = HashEmbedder()
    hid = seed_demo(clean_db, emb, today=TODAY)
    seed_demo_investments(clean_db, TODAY)
    ctx = ToolContext(tenant_factory(clean_db, hid), emb, "America/Sao_Paulo", TODAY)
    monkeypatch.setattr(server, "_ctx", ctx)
    return ctx


def call(coro_fn):
    return anyio.run(coro_fn)


def test_client_lists_read_only_tools(demo):
    async def go():
        async with Client(server.mcp) as c:
            return (await c.list_tools()).tools

    tools = call(go)
    assert [t.name for t in tools] == ["buscar_produtos", "gastos_periodo", "historico_produto", "menor_preco",
                                       "duracao_produto", "combustivel", "carteira", "simular_aporte"]
    assert all(t.annotations.read_only_hint for t in tools)
    assert tools[0].input_schema["required"] == ["consulta"]


def test_client_calls_tools(demo):
    async def go():
        async with Client(server.mcp) as c:
            found = await c.call_tool("buscar_produtos", {"consulta": "cartela de ovo"})
            key = found.structured_content["produtos"][0]["key"]
            dur = await c.call_tool("duracao_produto", {"produto": "cartela de ovo", "nomes": [key]})
            fuel = await c.call_tool("combustivel", {"meses": 6})
            week = await c.call_tool("gastos_periodo", {"periodo": "semana", "data_referencia": "2026-12-02"})
            aporte = await c.call_tool("simular_aporte", {"valor": 2000})
            return key, dur.structured_content, fuel.structured_content, week.structured_content, \
                aporte.structured_content

    key, dur, fuel, week, aporte = call(go)
    assert aporte["simulacao"] is True and aporte["ordens"]
    assert key == "OVO BCO EXT C 30"
    assert dur["status"] == "ok" and 9 <= dur["days_per_unit"] <= 16  # ovos a cada ~12 dias na demo
    assert fuel["cheapest_station"]["station"] == "Posto Ale Rodovia"
    assert week["total"] > 0 and week["start"] == "2026-11-30"


@pytest.mark.skipif(not TEST_DB.startswith("postgresql"), reason="só Postgres: usuário e RLS de verdade")
def test_read_only_role_sees_family_and_cannot_write(clean_db):
    emb = HashEmbedder()
    hid = seed_demo(clean_db, emb, today=TODAY)
    seed_demo_investments(clean_db, TODAY)
    engine = clean_db.kw["bind"]
    raw = engine.raw_connection()  # cursor cru: o SQL usa format('%I'), que o psycopg2 leria como parâmetro
    try:
        with raw.cursor() as cur:
            cur.execute((ROOT / "db" / "mcp_leitura.sql").read_text(encoding="utf-8"))
            cur.execute("alter role mcp_leitura password 'teste-leitura'")
        raw.commit()
    finally:
        raw.close()
    url = engine.url.set(username="mcp_leitura", password="teste-leitura")
    ro = sessionmaker(bind=create_engine(url, poolclass=NullPool), expire_on_commit=False)
    sessions = tenant_factory(ro, hid)
    with session_scope(sessions) as s:
        assert search_products(s, emb, "ovos")[0].key == "OVO BCO EXT C 30"  # pgvector com o usuário só-leitura
    ctx = ToolContext(sessions, emb, "America/Sao_Paulo", TODAY)
    assert run_tool(ctx, "simular_aporte", {"valor": 1000})["ordens"]  # lê política e cotações
    with pytest.raises(Exception, match="permission denied"):
        with session_scope(sessions) as s:
            s.add(FuelFillup(filled_on=TODAY, liters=1, price_per_liter=1, total=1, source="texto"))
    with pytest.raises(Exception, match="permission denied"):
        with ro() as s:
            s.execute(text("select count(*) from inv_transactions"))
