"""Agente do bot: pergunta em linguagem natural -> Gemini com function calling -> resposta.

Laço (no máximo MAX_STEPS rodadas):
  1. manda a pergunta + a lista de ferramentas (nome, descrição, parâmetros)
  2. se o modelo pedir uma ferramenta (functionCall), executa (app/assistente/tools.py)
     e devolve o resultado (functionResponse)
  3. quando o modelo responde com texto, é a resposta final

O modelo só redige: os números vêm do resultado das ferramentas (regra do SYSTEM_PROMPT).
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional, Sequence

import httpx

from app.assistente.tools import TOOLS, ToolContext, run_tool

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
MAX_STEPS = 4

SYSTEM_PROMPT = """\
Você responde perguntas sobre o consumo de mercado e de combustível de uma casa e sobre a
carteira de investimentos do casal, em português do Brasil.
Hoje é {today}.

Regras:
- Use SEMPRE as ferramentas para obter dados. Nunca invente números, datas, preços ou mercados.
- Todo número da resposta tem que estar no resultado de uma ferramenta.
- Cite as evidências: datas, mercados/postos e quais produtos das notas foram considerados.
- Se a ferramenta disser poucos dados ou produto não encontrado, diga isso com clareza.
- Confira "produtos_considerados": se algum claramente não é o que a pessoa perguntou
  (ex.: OVOMALTINE numa pergunta sobre ovo), chame a ferramenta de novo passando em "nomes"
  só as keys certas.
- Valores em reais no formato R$ 1.234,56. Datas no formato dd/mm.
- Responda curto (até 6 linhas), em texto simples, sem markdown.
- Investimentos: só descreva o que as ferramentas carteira e simular_aporte devolvem. Nunca sugira
  ativo, classe ou valor por conta própria; a sugestão é do motor que segue a política do casal.
"""


class AssistantError(Exception):
    pass


def declarations() -> list[dict[str, Any]]:
    """As ferramentas no formato `functionDeclarations` do Gemini."""
    return [{"name": t.name, "description": t.description, "parameters": t.schema()} for t in TOOLS]


class GeminiAssistant:
    def __init__(self, api_key: str, models: Sequence[str], client: Optional[httpx.Client] = None,
                 timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.models = list(models)
        self.client = client or httpx.Client(timeout=timeout)

    def ask(self, ctx: ToolContext, question: str) -> str:
        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": question}]}]
        for _ in range(MAX_STEPS):
            candidate = self._generate(ctx, contents)
            content = candidate.get("content") or {"role": "model", "parts": []}
            parts = content.get("parts") or []
            calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not calls:
                text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if not text:
                    raise AssistantError("o modelo não respondeu")
                return text
            # devolve o turno do modelo como veio (inclui as assinaturas de raciocínio)
            contents.append({"role": "model", "parts": parts})
            responses = []
            for call in calls:
                result = run_tool(ctx, call.get("name", ""), call.get("args") or {})
                logger.info("assistente: %s(%s) -> %d bytes", call.get("name"),
                            json.dumps(call.get("args") or {}, ensure_ascii=False), len(json.dumps(result)))
                responses.append({"functionResponse": {"name": call.get("name"), "response": result}})
            contents.append({"role": "user", "parts": responses})
        raise AssistantError("a pergunta precisou de ferramentas demais")

    def _generate(self, ctx: ToolContext, contents: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.api_key:
            raise AssistantError("GEMINI_API_KEY não configurada")
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT.format(today=ctx.today.isoformat())}]},
            "contents": contents,
            "tools": [{"functionDeclarations": declarations()}],
            "generationConfig": {"temperature": 0},
        }
        problem = "erro desconhecido"
        for model in self.models:  # mesmo fallback da extração: 429/404/5xx -> próximo modelo
            try:
                resp = self.client.post(f"{GEMINI_BASE_URL}/models/{model}:generateContent", json=body,
                                        headers={"x-goog-api-key": self.api_key})
            except httpx.HTTPError as exc:
                problem = f"falha de rede: {exc}"
                continue
            if resp.status_code in (404, 429, 500, 502, 503, 504):
                problem = f"{model} indisponível (HTTP {resp.status_code})"
                continue
            if resp.status_code >= 300:
                logger.error("assistente %s: HTTP %s %s", model, resp.status_code, resp.text[:300])
                raise AssistantError(f"a IA recusou a pergunta (HTTP {resp.status_code})")
            candidates = resp.json().get("candidates") or []
            if not candidates:
                raise AssistantError("a IA não devolveu resposta")
            return candidates[0]
        raise AssistantError(problem)
