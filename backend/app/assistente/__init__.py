"""Assistente de perguntas sobre o consumo.

- `tools.py` as ferramentas (definidas UMA vez): busca semântica + métricas em SQL
- `agent.py` o laço de function calling com o Gemini, usado pelo bot do Telegram

O servidor MCP (`backend/mcp_server/server.py`) expõe as mesmas ferramentas para
qualquer cliente MCP (Claude Desktop, Claude Code, MCP Inspector).
"""
