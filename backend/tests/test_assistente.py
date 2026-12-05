"""Assistente: ferramentas (RAG + métricas), laço de function calling e o bot usando os dois."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal

import httpx
import pytest

from app import fuel, messages, repository
from app.assistente import agent, tools
from app.assistente.tools import ToolContext, run_tool
from app.db import session_scope
from app.models import FuelFillup
from app.rag.embeddings import HashEmbedder
from app.rag.index import index_products
from app.schemas import ReceiptExtraction

from .test_bot import callback_update, make_bot, text_update, unlinked_bot  # noqa: F401 (fixtures)

TZ = "America/Sao_Paulo"
TODAY = date(2026, 12, 5)


def save(s, store, when, items):
    data = {"store_name": store, "items": [
        {"description": d, "quantity": q, "unit": "UN", "unit_price": pr, "total_price": round(q * pr, 2),
         "category": c} for d, q, pr, c in items]}
    total = sum(Decimal(str(round(q * pr, 2))) for _, q, pr, _ in items)
    repository.save_receipt(s, ReceiptExtraction.model_validate(data), purchased_at=when, items_sum=total,
                            total_amount=total, confirmation_mode="auto", image_path=None, chat_id=None,
                            model="t", raw=None)


def day(m, d):
    return datetime(2026, m, d, 15, tzinfo=timezone.utc)


@pytest.fixture
def ctx(sessions):
    emb = HashEmbedder()
    with session_scope(sessions) as s:
        save(s, "MERCADO A", day(10, 1), [("OVO BCO EXT C/30", 1, 18.90, "Carnes e ovos"),
                                          ("ACHOC OVOMALTINE 400G", 1, 14.50, "Mercearia")])
        save(s, "MERCADO B", day(10, 13), [("OVO BCO EXT C/30", 1, 16.50, "Carnes e ovos")])
        save(s, "MERCADO A", day(10, 25), [("OVOS VERM GDE 30UN", 2, 19.90, "Carnes e ovos")])
        save(s, "MERCADO A", day(11, 18), [("OVO BCO EXT C/30", 1, 17.90, "Carnes e ovos"),
                                           ("CAFE PILAO TRAD 500G", 1, 21.90, "Mercearia")])
        fuel.create_from_text(s, fuel.parse_fuel_text("abasteci 40L a 6,19 no Shell", date(2026, 11, 20)))
        fuel.create_from_text(s, fuel.parse_fuel_text("abasteci 40L a 5,99 no Ale", date(2026, 12, 2)))
        index_products(s, emb)
    return ToolContext(sessions, emb, TZ, TODAY)


# ------------------------------------------------------------------ ferramentas
def test_tools_have_schema_for_the_llm():
    names = [t.name for t in tools.TOOLS]
    assert names == ["buscar_produtos", "gastos_periodo", "historico_produto", "menor_preco",
                     "duracao_produto", "combustivel", "carteira", "simular_aporte"]
    for t in tools.TOOLS:
        assert t.description and t.schema()["type"] == "object"
        assert set(t.required) <= set(t.parameters)


def test_buscar_produtos(ctx):
    out = run_tool(ctx, "buscar_produtos", {"consulta": "ovo"})
    keys = [p["key"] for p in out["produtos"]]
    assert keys[0] in ("OVO BCO EXT C 30", "OVOS VERM GDE 30UN")
    json.dumps(out)  # tudo serializável


def test_duracao_produto_is_grounded_in_sql(ctx):
    out = run_tool(ctx, "duracao_produto", {"produto": "cartela de ovo"})
    assert out["encontrado"] is True
    considered = {p["key"] for p in out["produtos_considerados"]}
    assert {"OVO BCO EXT C 30", "OVOS VERM GDE 30UN"} <= considered
    assert out["status"] == "ok" and out["purchases"] == 4
    # 01/10->13/10: 12 dias/1; 13/10->25/10: 12/1; 25/10->18/11: 24/2 = 12 -> mediana 12
    assert out["days_per_unit"] == 12.0 and out["first"] == "2026-10-01"


def test_menor_preco_and_historico(ctx):
    out = run_tool(ctx, "menor_preco", {"produto": "ovo branco", "nomes": ["OVO BCO EXT C 30"]})
    assert [p["key"] for p in out["produtos_considerados"]] == ["OVO BCO EXT C 30"]
    assert out["cheapest"]["store"] == "MERCADO B" and out["cheapest"]["unit_price"] == 16.5
    assert [s["store"] for s in out["by_store"]] == ["MERCADO B", "MERCADO A"]
    hist = run_tool(ctx, "historico_produto", {"produto": "café"})
    assert hist["compras_mais_recentes_primeiro"][0]["store"] == "MERCADO A"


def test_gastos_periodo_and_combustivel(ctx):
    month = run_tool(ctx, "gastos_periodo", {"periodo": "mes", "data_referencia": "2026-11-10"})
    assert month["mercado"] == 39.8 and month["combustivel"] == 247.6
    fuel_out = run_tool(ctx, "combustivel", {"meses": 3})
    assert fuel_out["cheapest_station"]["station"] == "Ale" and len(fuel_out["price_series"]) == 2


def test_tool_errors_become_json(ctx):
    assert "erro" in run_tool(ctx, "nao_existe", {})
    assert "erro" in run_tool(ctx, "gastos_periodo", {"periodo": "ano"})
    assert run_tool(ctx, "historico_produto", {"produto": "parafuso", "extra": 1})["encontrado"] is False


# ------------------------------------------------------------------ investimentos
def _seed_policy(sessions):
    import yaml
    from pathlib import Path

    from app.invest import repository as inv_repo
    from app.models import InvAsset, InvMarketSeries, InvPrice

    example = Path(__file__).resolve().parents[2] / "politica.example.yaml"
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, yaml.safe_load(example.read_text(encoding="utf-8")), with_positions=True)
        for a in s.query(InvAsset):
            s.add(InvPrice(asset_id=a.id, price_date=TODAY, close=Decimal("50"), currency=a.currency, source="t"))
        s.add(InvMarketSeries(series="USDBRL", ref_date=TODAY, value=Decimal("5.40")))


def test_investment_tools_without_policy_return_error(ctx):
    assert "Nenhuma política" in run_tool(ctx, "carteira", {})["erro"]
    assert "erro" in run_tool(ctx, "simular_aporte", {"valor": 1000})


def test_carteira_and_simular_aporte_follow_the_engine(ctx):
    from app.invest.engine import suggest
    from app.invest.web import current_policy

    _seed_policy(ctx.sessions)
    cart = run_tool(ctx, "carteira", {})
    assert cart["carteira"]["total"] > 0 and cart["metas"]["goals"]
    out = run_tool(ctx, "simular_aporte", {"valor": 1500})
    assert out["simulacao"] is True and out["valor"] == 1500.0
    with session_scope(ctx.sessions) as s:
        policy, _, _ = current_policy(s)
        expected = suggest(Decimal("1500"), policy.goals, TODAY, policy.min_order)
    # o resultado é exatamente o do motor determinístico: o LLM não escolhe ativo
    assert [(o["ativo"], o["valor"]) for o in out["ordens"]] == \
           [(o.asset_code, float(o.amount)) for o in expected.orders]
    assert round(sum(o["valor"] for o in out["ordens"]) + out["troco"], 2) == 1500.0
    assert "erro" in run_tool(ctx, "simular_aporte", {"valor": -10})
    json.dumps(out)


# ------------------------------------------------------------------ laço do agente
def fake_gemini(script):
    """Responde em sequência: cada item é a lista de `parts` do modelo."""
    calls = []

    def handler(request):
        body = json.loads(request.read())
        calls.append(body)
        parts = script[len(calls) - 1]
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": parts}}]})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_agent_calls_tool_then_answers(ctx):
    client, calls = fake_gemini([
        [{"functionCall": {"name": "duracao_produto", "args": {"produto": "cartela de ovo"}},
          "thoughtSignature": "abc"}],
        [{"text": "Uma cartela dura uns 12 dias."}],
    ])
    bot = agent.GeminiAssistant("k", ["modelo-a"], client=client)
    assert bot.ask(ctx, "quanto tempo dura uma cartela de ovo?") == "Uma cartela dura uns 12 dias."
    first, second = calls
    assert {d["name"] for d in first["tools"][0]["functionDeclarations"]} == {t.name for t in tools.TOOLS}
    assert "2026-12-05" in first["systemInstruction"]["parts"][0]["text"]
    # o turno do modelo volta intacto (com a assinatura) e o resultado da ferramenta vai junto
    assert second["contents"][1] == {"role": "model", "parts": [
        {"functionCall": {"name": "duracao_produto", "args": {"produto": "cartela de ovo"}},
         "thoughtSignature": "abc"}]}
    response = second["contents"][2]["parts"][0]["functionResponse"]
    assert response["name"] == "duracao_produto" and response["response"]["days_per_unit"] == 12.0


def test_agent_falls_back_to_next_model_and_limits_steps(ctx):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "modelo-a" in str(request.url):
            return httpx.Response(429)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"functionCall": {"name": "buscar_produtos", "args": {"consulta": "ovo"}}}]}}]})

    bot = agent.GeminiAssistant("k", ["modelo-a", "modelo-b"], client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(agent.AssistantError):
        bot.ask(ctx, "ovo?")  # o modelo nunca para de pedir ferramenta
    assert any("modelo-b" in u for u in seen)


# ------------------------------------------------------------------ bot
class FakeAssistant:
    def __init__(self, answer="Resposta <b>com</b> & tal", error=None):
        self.answer, self.error, self.questions = answer, error, []

    def ask(self, ctx, question):
        self.questions.append((ctx, question))
        if self.error:
            raise self.error
        return self.answer


def test_bot_routes_free_text_to_assistant(make_bot, sessions):
    bot, tg = make_bot()
    bot.embedder, bot.assistant = HashEmbedder(), FakeAssistant()
    bot.handle_update(text_update("quanto tempo dura uma cartela de ovo?"))
    ctx, question = bot.assistant.questions[0]
    assert question == "quanto tempo dura uma cartela de ovo?" and ctx.tz == TZ
    assert tg.sent[-1]["text"] == "Resposta &lt;b&gt;com&lt;/b&gt; &amp; tal"  # texto do LLM escapado

    bot.assistant = FakeAssistant(error=RuntimeError("fora do ar"))
    bot.handle_update(text_update("e o café?"))
    assert "Não consegui responder" in tg.sent[-1]["text"]


def test_bot_fuel_text_and_undo(make_bot, sessions):
    bot, tg = make_bot()
    bot.now = lambda: datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    bot.handle_update(text_update("abasteci 40L a 6,19 no Shell"))
    msg = tg.sent[-1]
    assert "247,60" in msg["text"] and "R$ 6,190/L" in msg["text"] and "Shell" in msg["text"]
    with session_scope(sessions) as s:
        fill = s.query(FuelFillup).one()
        assert fill.filled_on == date(2026, 12, 5)
    data = msg["markup"]["inline_keyboard"][0][0]["callback_data"]
    bot.handle_update(callback_update(data))
    assert "desfeito" in tg.edits[-1]["text"]
    with session_scope(sessions) as s:
        assert s.query(FuelFillup).count() == 0

    bot.handle_update(text_update("abasteci bastante"))
    assert tg.sent[-1]["text"] == messages.FUEL_USAGE


def test_bot_week_and_fuel_commands(make_bot, sessions):
    bot, tg = make_bot()
    bot.now = lambda: datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    bot.handle_update(text_update("/combustivel"))
    assert "Nenhum abastecimento" in tg.sent[-1]["text"]
    bot.handle_update(text_update("abasteci 40L a 6,19 no Shell"))
    bot.handle_update(text_update("abasteci 40L a 5,99 no Ale"))
    bot.handle_update(text_update("/combustivel"))
    assert "Mais barato em média: <b>Ale</b>" in tg.sent[-1]["text"]
    bot.handle_update(text_update("/semana"))
    text = tg.sent[-1]["text"]
    assert "30/11/2026 a 06/12/2026" in text and "R$ 487,20" in text
