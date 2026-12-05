"""Servidor MCP do consumo: expõe as ferramentas do assistente para qualquer cliente MCP.

MCP (Model Context Protocol) é um protocolo aberto: o cliente (Claude Desktop, Claude Code,
MCP Inspector...) inicia este processo, pergunta "quais ferramentas você tem?" (tools/list)
e chama as que quiser (tools/call). Aqui o transporte é stdio: as mensagens JSON-RPC vão
pela entrada e saída padrão do processo, então nada fica exposto na rede.

As ferramentas são as MESMAS do bot (app/assistente/tools.py): este arquivo só as registra
no servidor. Todas são só leitura, e em produção a conexão usa um usuário do Postgres que
só tem SELECT (db/mcp_leitura.sql): mesmo que o modelo quisesse, o banco não deixaria escrever.

Rodar:
    python backend/mcp_server/server.py --demo        # dados fictícios em SQLite (sem chave: sem rede)
    python backend/mcp_server/server.py               # banco de verdade (variáveis abaixo)

Variáveis: MCP_DATABASE_URL (ou DATABASE_URL), GEMINI_API_KEY (embeddings da pergunta),
MCP_HOUSEHOLD_ID (padrão: a casa da família), APP_TIMEZONE.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Optional

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp_types import ToolAnnotations  # noqa: E402

from app.assistente import tools  # noqa: E402
from app.assistente.tools import ToolContext  # noqa: E402

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

mcp = MCPServer(
    name="consumo",
    title="Consumo de mercado e combustível",
    instructions=(
        "Dados das notas fiscais de mercado e dos abastecimentos de uma casa. "
        "Os números vêm de SQL; produtos em texto livre são achados por busca semântica (pgvector). "
        "Confira 'produtos_considerados' e, se algum não for o perguntado, chame de novo com 'nomes'."
    ),
)

_ctx: Optional[ToolContext] = None


def context() -> ToolContext:
    if _ctx is None:
        raise RuntimeError("servidor não configurado (chame setup())")
    return _ctx


# ------------------------------------------------------------------ ferramentas
# Cada função só repassa para app/assistente/tools.py. A docstring vira a descrição
# que o cliente mostra ao modelo; os tipos dos parâmetros viram o JSON Schema.

@mcp.tool(annotations=READ_ONLY)
def buscar_produtos(consulta: str) -> dict[str, Any]:
    """Busca semântica: produtos das notas com nome parecido com a consulta (as notas abreviam,
    ex.: 'OVO BCO EXT C/30'). Devolve key, nome, categoria e distância (0 = idêntico)."""
    return tools.run_tool(context(), "buscar_produtos", {"consulta": consulta})


@mcp.tool(annotations=READ_ONLY)
def gastos_periodo(periodo: str = "mes", data_referencia: Optional[str] = None) -> dict[str, Any]:
    """Quanto foi gasto na 'semana' (seg-dom) ou no 'mes' que contém data_referencia (AAAA-MM-DD,
    padrão hoje): total, mercado, combustível, período anterior, por categoria e itens que mais pesaram."""
    return tools.run_tool(context(), "gastos_periodo", {"periodo": periodo, "data_referencia": data_referencia})


@mcp.tool(annotations=READ_ONLY)
def historico_produto(produto: str, nomes: Optional[list[str]] = None) -> dict[str, Any]:
    """Quando um produto foi comprado (data, mercado, quantidade, preço). `nomes` (opcional)
    restringe às keys exatas devolvidas por buscar_produtos."""
    return tools.run_tool(context(), "historico_produto", {"produto": produto, "nomes": nomes})


@mcp.tool(annotations=READ_ONLY)
def menor_preco(produto: str, nomes: Optional[list[str]] = None) -> dict[str, Any]:
    """Compra e mercado em que o produto saiu mais barato (preço unitário), último preço e
    resumo por mercado."""
    return tools.run_tool(context(), "menor_preco", {"produto": produto, "nomes": nomes})


@mcp.tool(annotations=READ_ONLY)
def duracao_produto(produto: str, nomes: Optional[list[str]] = None) -> dict[str, Any]:
    """Quanto tempo dura uma unidade do produto (mediana de dias até a compra seguinte dividido
    pela quantidade comprada) e a estimativa da próxima compra."""
    return tools.run_tool(context(), "duracao_produto", {"produto": produto, "nomes": nomes})


@mcp.tool(annotations=READ_ONLY)
def combustivel(meses: int = 12) -> dict[str, Any]:
    """Abastecimentos dos últimos `meses`: preço do litro no tempo, posto mais barato, litros e total."""
    return tools.run_tool(context(), "combustivel", {"meses": meses})


@mcp.tool(annotations=READ_ONLY)
def carteira() -> dict[str, Any]:
    """Carteira de investimentos: valor por objetivo e classe contra a política, posições fora dela e metas."""
    return tools.run_tool(context(), "carteira", {})


@mcp.tool(annotations=READ_ONLY)
def simular_aporte(valor: float) -> dict[str, Any]:
    """Simula onde aportar `valor` (R$) seguindo a política (motor determinístico). Não salva nada."""
    return tools.run_tool(context(), "simular_aporte", {"valor": valor})


# ------------------------------------------------------------------ configuração
def setup(demo: bool = False) -> ToolContext:
    """Liga o banco e o embedder. --demo: SQLite temporário com dados fictícios e embedder falso."""
    global _ctx
    from app import db
    from app.config import get_settings
    from app.consumo import local_today
    from app.models import FAMILY_HOUSEHOLD_ID, Base
    from app.rag.embeddings import GeminiEmbedder, HashEmbedder
    from app.tenant import tenant_factory

    if demo:
        path = Path(tempfile.gettempdir()) / "consumo_mcp_demo.sqlite"
        path.unlink(missing_ok=True)
        os.environ["DATABASE_URL"] = f"sqlite:///{path.as_posix()}"
    elif os.environ.get("MCP_DATABASE_URL"):
        os.environ["DATABASE_URL"] = os.environ["MCP_DATABASE_URL"]
    get_settings.cache_clear()
    settings = get_settings()
    factory = db.configure(settings.database_url)

    if demo:
        from app.demo import seed_demo, seed_demo_investments

        # com chave, a demo usa os embeddings de verdade (busca semântica real em dados fictícios)
        embedder = (GeminiEmbedder(settings.gemini_api_key, settings.gemini_embedding_model)
                    if settings.gemini_api_key else HashEmbedder())
        Base.metadata.create_all(factory.kw["bind"])
        household = seed_demo(factory, embedder)
        seed_demo_investments(factory)
    else:
        if not settings.gemini_api_key:
            raise SystemExit("GEMINI_API_KEY não configurada (ou rode com --demo)")
        embedder = GeminiEmbedder(settings.gemini_api_key, settings.gemini_embedding_model)
        household = uuid.UUID(os.environ.get("MCP_HOUSEHOLD_ID", str(FAMILY_HOUSEHOLD_ID)))

    _ctx = ToolContext(tenant_factory(factory, household), embedder, settings.timezone,
                       local_today(settings.timezone))
    return _ctx


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor MCP do consumo (stdio)")
    parser.add_argument("--demo", action="store_true", help="dados fictícios, sem banco nem rede")
    args = parser.parse_args()
    import logging

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)  # stdout é do protocolo
    setup(demo=args.demo)
    mcp.run("stdio")


if __name__ == "__main__":
    main()
