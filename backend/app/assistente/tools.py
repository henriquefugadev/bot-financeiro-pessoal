"""Ferramentas do assistente: o que um LLM pode consultar sobre o consumo da casa.

Cada ferramenta tem nome, descrição e parâmetros em JSON Schema (é isso que o modelo lê
para decidir o que chamar) e uma função Python que faz o trabalho. Todas são SÓ LEITURA.

As que recebem `produto` (texto livre, ex.: "cartela de ovo") fazem o RAG:
  1. busca semântica dos nomes de produto parecidos (pgvector)      -> retrieve
  2. métrica em SQL só com esses produtos (app/consumo.py)          -> números
  3. devolvem os números + os produtos considerados como evidência  -> augment
O texto final quem escreve é o LLM (generate), a partir desse resultado.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session, sessionmaker

from app import consumo
from app.db import session_scope
from app.invest.engine import suggest
from app.invest.web import current_policy, goals_view, market, outside_positions, portfolio_view
from app.periods import shift_month
from app.rag.embeddings import Embedder
from app.rag.index import lookup, search_products

MAX_PURCHASES_SHOWN = 20


@dataclass
class ToolContext:
    sessions: sessionmaker  # presas à casa (tenant_factory)
    embedder: Embedder
    tz: str
    today: date


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., dict[str, Any]]
    required: list[str] = field(default_factory=list)

    def schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.parameters, "required": self.required}


def to_plain(value: Any) -> Any:
    """Decimal/date/uuid -> tipos de JSON (o LLM e o MCP só falam JSON)."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    return value


# ------------------------------------------------------------------ implementação
def _retrieve(s: Session, ctx: ToolContext, produto: str, nomes: Optional[list[str]] = None):
    """Produtos para a métrica: os `nomes` exatos, se o modelo já escolheu (depois de ver
    `produtos_considerados`), ou a busca semântica pelo texto livre (o "R" do RAG)."""
    matches = lookup(s, nomes) if nomes else search_products(s, ctx.embedder, produto)
    return matches, [m.as_dict() for m in matches]


def _not_found(produto: str) -> dict[str, Any]:
    return {"encontrado": False, "produto": produto,
            "mensagem": f"Nenhum produto parecido com '{produto}' nas notas salvas."}


def buscar_produtos(s: Session, ctx: ToolContext, consulta: str) -> dict[str, Any]:
    _, found = _retrieve(s, ctx, consulta)
    return {"consulta": consulta, "produtos": found}


def gastos_periodo(s: Session, ctx: ToolContext, periodo: str = "mes",
                   data_referencia: Optional[str] = None) -> dict[str, Any]:
    ref = date.fromisoformat(data_referencia) if data_referencia else ctx.today
    return consumo.spending_summary(s, periodo, ref, ctx.tz)


def historico_produto(s: Session, ctx: ToolContext, produto: str,
                      nomes: Optional[list[str]] = None) -> dict[str, Any]:
    matches, found = _retrieve(s, ctx, produto, nomes)
    if not matches:
        return _not_found(produto)
    items = consumo.purchases(s, [m.key for m in matches], ctx.tz)
    recent = [p.as_dict() for p in reversed(items)][:MAX_PURCHASES_SHOWN]
    return {"encontrado": True, "produtos_considerados": found, "total_compras": len(items),
            "compras_mais_recentes_primeiro": recent}


def menor_preco(s: Session, ctx: ToolContext, produto: str,
                nomes: Optional[list[str]] = None) -> dict[str, Any]:
    matches, found = _retrieve(s, ctx, produto, nomes)
    if not matches:
        return _not_found(produto)
    items = consumo.purchases(s, [m.key for m in matches], ctx.tz)
    return {"encontrado": True, "produtos_considerados": found, **consumo.cheapest(items),
            "observacao": "Preço unitário por linha da nota; só compare embalagens iguais."}


def duracao_produto(s: Session, ctx: ToolContext, produto: str,
                    nomes: Optional[list[str]] = None) -> dict[str, Any]:
    matches, found = _retrieve(s, ctx, produto, nomes)
    if not matches:
        return _not_found(produto)
    items = consumo.purchases(s, [m.key for m in matches], ctx.tz)
    return {"encontrado": True, "produtos_considerados": found,
            **consumo.duration(items, today=ctx.today),
            "metodo": "Mediana de (dias até a compra seguinte / quantidade comprada). "
                      "Só enxerga compras registradas por nota."}


def combustivel(s: Session, ctx: ToolContext, meses: int = 12) -> dict[str, Any]:
    since = shift_month(date(ctx.today.year, ctx.today.month, 1), -(max(1, int(meses)) - 1))
    data = consumo.fuel_summary(s, since=since)
    data["fillups"] = data["fillups"][-MAX_PURCHASES_SHOWN:]
    return {"desde": since, **data}


# --- investimentos: só leitura da carteira e SIMULAÇÃO do motor determinístico --------
# O LLM não escolhe ativo: quem decide é app/invest/engine.py seguindo a política do casal.
def carteira(s: Session, ctx: ToolContext) -> dict[str, Any]:
    policy, _, latest = current_policy(s)  # PolicyError (ValueError) vira {"erro": ...}
    _, prices, usd = market(s)
    return {"carteira": portfolio_view(policy, outside_positions(s, prices, usd), latest),
            "metas": goals_view(policy, ctx.today)}


def simular_aporte(s: Session, ctx: ToolContext, valor: float) -> dict[str, Any]:
    policy, _, _ = current_policy(s)
    amount = Decimal(str(valor))
    result = suggest(amount, policy.goals, ctx.today, policy.min_order)
    return {
        "simulacao": True,
        "aviso": "Simulação do motor de aporte com a política cadastrada; nada foi salvo. "
                 "Proventos pendentes não entram (use /aporte no bot para a sugestão oficial).",
        "valor": result.amount,
        "objetivos": [{"codigo": g.code, "nome": g.name, "valor": g.amount,
                       "em_risco": g.at_risk, "esperando_reserva": g.waiting} for g in result.goals if g.amount],
        "ordens": [{"objetivo": o.goal_code, "classe": o.class_code, "ativo": o.asset_code,
                    "valor": o.amount, "quantidade": o.quantity, "preco": o.price} for o in result.orders],
        "troco": result.leftover,
    }


_PRODUTO = {
    "produto": {"type": "string", "description": "Produto em linguagem natural, ex.: 'cartela de ovo', 'café'."},
    "nomes": {"type": "array", "items": {"type": "string"},
              "description": "Opcional: só estes produtos (campo 'key' de buscar_produtos ou de "
                             "'produtos_considerados'). Use para tirar um produto que não é o perguntado."},
}

TOOLS: list[Tool] = [
    Tool(
        "buscar_produtos",
        "Busca semântica: lista os produtos das notas fiscais com nome parecido com a consulta "
        "(as notas abreviam, ex.: 'OVO BCO EXT C/30'). Use para descobrir como um produto aparece nas notas.",
        {"consulta": {"type": "string", "description": "O que procurar, ex.: 'ovo', 'papel higiênico'."}},
        buscar_produtos, ["consulta"],
    ),
    Tool(
        "gastos_periodo",
        "Quanto foi gasto na semana (segunda a domingo) ou no mês: total, mercado, combustível, "
        "comparação com o período anterior, gasto por categoria de item e os itens que mais pesaram.",
        {
            "periodo": {"type": "string", "enum": ["semana", "mes"], "description": "semana ou mes"},
            "data_referencia": {"type": "string", "description": "Uma data dentro do período, AAAA-MM-DD. Padrão: hoje."},
        },
        gastos_periodo, ["periodo"],
    ),
    Tool(
        "historico_produto",
        "Quando um produto foi comprado: data, mercado, quantidade e preço de cada compra.",
        _PRODUTO, historico_produto, ["produto"],
    ),
    Tool(
        "menor_preco",
        "Em qual compra e em qual mercado um produto saiu mais barato (preço unitário), "
        "o último preço pago e o resumo por mercado.",
        _PRODUTO, menor_preco, ["produto"],
    ),
    Tool(
        "duracao_produto",
        "Quanto tempo dura um produto (ex.: uma cartela de ovo), estimado pelo intervalo entre "
        "as compras e pela quantidade comprada. Também estima a próxima compra.",
        _PRODUTO, duracao_produto, ["produto"],
    ),
    Tool(
        "combustivel",
        "Abastecimentos: preço do litro ao longo do tempo, posto mais barato (média e mínimo), litros e total.",
        {"meses": {"type": "integer", "description": "Quantos meses para trás. Padrão: 12."}},
        combustivel,
    ),
    Tool(
        "carteira",
        "Carteira de investimentos do casal: valor por objetivo e por classe contra a meta da "
        "política, posições fora da política e situação de cada meta (quanto falta, aporte mensal necessário).",
        {}, carteira,
    ),
    Tool(
        "simular_aporte",
        "Simula onde aportar um valor seguindo a política de investimentos (motor determinístico, "
        "sem opinião do modelo). Só simula: não salva nada.",
        {"valor": {"type": "number", "description": "Valor do aporte em reais, ex.: 1500."}},
        simular_aporte, ["valor"],
    ),
]

BY_NAME = {t.name: t for t in TOOLS}


def run_tool(ctx: ToolContext, name: str, args: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Executa uma ferramenta numa sessão da casa e devolve JSON puro. Erro vira {"erro": ...}."""
    tool = BY_NAME.get(name)
    if tool is None:
        return {"erro": f"ferramenta desconhecida: {name}"}
    args = {k: v for k, v in (args or {}).items() if k in tool.parameters}
    try:
        with session_scope(ctx.sessions) as s:
            return to_plain(tool.handler(s, ctx, **args))
    except (ValueError, TypeError) as exc:
        return {"erro": str(exc)}
