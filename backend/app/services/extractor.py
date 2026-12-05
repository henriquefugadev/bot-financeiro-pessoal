"""Extração de nota fiscal por foto usando a API do Gemini (tier gratuito).

- A imagem vai inline (base64) — o Gemini não baixa links do Supabase.
- A resposta é forçada a seguir um JSON schema (structured output).
- Se um modelo estiver sem cota (429) ou indisponível (404/5xx), tenta o próximo
  da lista GEMINI_MODELS.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Optional, Sequence

import httpx
from pydantic import ValidationError

from app.consumo import ITEM_CATEGORIES
from app.schemas import ReceiptExtraction

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class ExtractionError(Exception):
    """Erro com mensagem que pode ser mostrada pro usuário no Telegram."""


EXTRACTION_PROMPT = """\
Você extrai dados de cupons fiscais brasileiros (NFC-e, DANFE NFC-e, cupom SAT, nota de mercado ou de posto de combustível).
A foto pode mostrar outros cupons ao fundo ou cortados nas bordas: considere APENAS o cupom principal,
o mais centralizado e legível.

Regras:
1. Transcreva TODOS os itens, na ordem impressa. A descrição pode quebrar em 2 linhas
   (ex.: "LINGUICA TOSCANA CHURRAS" + "CO" = "LINGUICA TOSCANA CHURRASCO"): junte as partes.
2. Copie os números exatamente como impressos, trocando vírgula decimal por ponto
   (ex.: "1,156Kg" -> quantity 1.156, unit "KG"; "18,48" -> 18.48). NÃO recalcule nem corrija valores.
3. code: código do produto impresso na linha (EAN ou código interno), só dígitos.
4. unit: unidade como impressa (UN, KG, PC, CX, SH, CT, L...).
5. discount: desconto impresso na linha do item (valor positivo), senão 0.
   discount_total: desconto total impresso no rodapé (valor positivo), senão 0.
6. total_amount: o valor "TOTAL R$" / "VALOR A PAGAR" / "VALOR TOTAL" do cupom (já com descontos).
7. store_name: nome fantasia do mercado (ex.: "SUPERMERCADO EXEMPLO"). legal_name: razão social (ex.: "EXEMPLO COMERCIO DE ALIMENTOS LTDA").
8. cnpj: CNPJ do emitente, 14 caracteres sem pontuação (CNPJs novos podem ter letras). NÃO use CPF do consumidor.
9. purchased_at: data e hora de EMISSÃO, no formato YYYY-MM-DDTHH:MM:SS (horário local).
   No cupom a data vem como DD/MM/AAAA ou DD:MM:AAAA.
10. access_key: chave de acesso de 44 dígitos (aparece em blocos de 4 perto do QR code), só dígitos.
11. Campo ilegível ou ausente: use null. NUNCA invente valores.
12. warnings: liste problemas de leitura (ex.: "item 5 com preço borrado", "cupom cortado no fim").
13. category de cada item, exatamente um destes valores: Hortifruti, Carnes e ovos, Laticínios,
    Padaria, Mercearia, Bebidas, Limpeza, Higiene, Congelados, Combustível, Outros.
    Cupom de posto: o combustível (GASOLINA, ETANOL, DIESEL) é um item com quantity = litros,
    unit "L", unit_price = preço por litro e category "Combustível".

Responda só com um objeto JSON com os campos: store_name, legal_name, cnpj, address, city,
purchased_at, access_key, nfce_number, items (lista de objetos com line_number, code, description,
quantity, unit, unit_price, total_price, discount, category), discount_total, total_amount, payment_method, warnings.
"""

_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "line_number": {"type": "integer", "nullable": True},
        "code": {"type": "string", "nullable": True},
        "description": {"type": "string"},
        "quantity": {"type": "number"},
        "unit": {"type": "string", "nullable": True},
        "unit_price": {"type": "number", "nullable": True},
        "total_price": {"type": "number"},
        "discount": {"type": "number", "nullable": True},
        "category": {"type": "string", "nullable": True, "enum": list(ITEM_CATEGORIES)},
    },
    "required": ["description", "quantity", "total_price"],
    "propertyOrdering": [
        "line_number", "code", "description", "quantity", "unit", "unit_price", "total_price", "discount",
        "category",
    ],
}

RECEIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "store_name": {"type": "string", "nullable": True},
        "legal_name": {"type": "string", "nullable": True},
        "cnpj": {"type": "string", "nullable": True},
        "address": {"type": "string", "nullable": True},
        "city": {"type": "string", "nullable": True},
        "purchased_at": {"type": "string", "nullable": True},
        "access_key": {"type": "string", "nullable": True},
        "nfce_number": {"type": "string", "nullable": True},
        "items": {"type": "array", "items": _ITEM_SCHEMA},
        "discount_total": {"type": "number", "nullable": True},
        "total_amount": {"type": "number", "nullable": True},
        "payment_method": {"type": "string", "nullable": True},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["items", "total_amount"],
    "propertyOrdering": [
        "store_name", "legal_name", "cnpj", "address", "city", "purchased_at", "access_key",
        "nfce_number", "items", "discount_total", "total_amount", "payment_method", "warnings",
    ],
}


@dataclass
class ExtractionResult:
    extraction: ReceiptExtraction
    raw: dict[str, Any]
    model: str


def _response_text(payload: dict[str, Any]) -> str:
    block = (payload.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise ExtractionError(f"O Gemini recusou a imagem ({block}). Tente outra foto.")
    candidates = payload.get("candidates") or []
    if not candidates:
        raise ExtractionError("O Gemini não devolveu resposta. Tente de novo.")
    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        reason = candidate.get("finishReason", "desconhecido")
        raise ExtractionError(f"O Gemini não conseguiu ler a nota (motivo: {reason}).")
    return text


def parse_model_json(text: str) -> dict[str, Any]:
    text = text.strip()
    # tolera ```json ... ``` caso o modelo ignore o responseMimeType
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ExtractionError("A resposta da IA veio num formato inválido. Tente de novo.")
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ExtractionError("A resposta da IA veio num formato inválido. Tente de novo.") from exc
    if not isinstance(data, dict):
        raise ExtractionError("A resposta da IA veio num formato inválido. Tente de novo.")
    return data


class GeminiExtractor:
    def __init__(
        self,
        api_key: str,
        models: Sequence[str],
        client: Optional[httpx.Client] = None,
        timeout: float = 60.0,
    ) -> None:
        if not models:
            raise ValueError("Nenhum modelo do Gemini configurado")
        self.api_key = api_key
        self.models = list(models)
        self.client = client or httpx.Client(timeout=timeout)

    def _request_body(self, image_bytes: bytes, mime_type: str, with_schema: bool = True) -> dict[str, Any]:
        generation_config: dict[str, Any] = {"temperature": 0, "responseMimeType": "application/json"}
        if with_schema:
            generation_config["responseSchema"] = RECEIPT_SCHEMA
        return {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": EXTRACTION_PROMPT},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": base64.b64encode(image_bytes).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": generation_config,
        }

    def _post(self, model: str, body: dict[str, Any]) -> httpx.Response:
        url = f"{GEMINI_BASE_URL}/models/{model}:generateContent"
        return self.client.post(url, json=body, headers={"x-goog-api-key": self.api_key})

    def extract(self, image_bytes: bytes, mime_type: str = "image/jpeg") -> ExtractionResult:
        if not self.api_key:
            raise ExtractionError("GEMINI_API_KEY não configurada no servidor.")

        body = self._request_body(image_bytes, mime_type)
        last_problem = "erro desconhecido"

        for model in self.models:
            try:
                resp = self._post(model, body)
                if resp.status_code == 400 and "API key" not in resp.text:
                    # Alguns modelos rejeitam partes do schema: tenta de novo só com JSON mode.
                    logger.warning("Gemini %s: 400 com schema (%s); tentando sem schema", model, resp.text[:300])
                    resp = self._post(model, self._request_body(image_bytes, mime_type, with_schema=False))
            except httpx.TimeoutException:
                logger.warning("Gemini %s: timeout", model)
                last_problem = "a IA demorou demais pra responder"
                continue
            except httpx.HTTPError as exc:
                logger.warning("Gemini %s: erro de rede: %s", model, exc)
                last_problem = "falha de rede ao chamar a IA"
                continue

            if resp.status_code == 429:
                logger.warning("Gemini %s: cota esgotada (429)", model)
                last_problem = "cota gratuita do Gemini esgotada no momento"
                continue
            if resp.status_code in (404, 500, 502, 503, 504):
                logger.warning("Gemini %s: HTTP %s %s", model, resp.status_code, resp.text[:300])
                last_problem = f"modelo {model} indisponível"
                continue
            if resp.status_code in (400, 401, 403):
                logger.error("Gemini %s: HTTP %s %s", model, resp.status_code, resp.text[:500])
                if "API key" in resp.text or resp.status_code in (401, 403):
                    raise ExtractionError("A chave do Gemini foi recusada. Confira a GEMINI_API_KEY.")
                last_problem = f"requisição recusada pelo modelo {model}"
                continue
            if resp.status_code >= 300:
                logger.error("Gemini %s: HTTP %s %s", model, resp.status_code, resp.text[:500])
                last_problem = f"erro HTTP {resp.status_code} da IA"
                continue

            payload = resp.json()
            data = parse_model_json(_response_text(payload))
            try:
                extraction = ReceiptExtraction.model_validate(data)
            except ValidationError as exc:
                logger.error("Gemini %s: JSON fora do schema: %s", model, exc)
                raise ExtractionError("A IA devolveu dados incompletos. Tente uma foto mais nítida.") from exc

            usage = payload.get("usageMetadata") or {}
            logger.info(
                "Gemini %s: %d itens extraídos (tokens in=%s out=%s)",
                model,
                len(extraction.items),
                usage.get("promptTokenCount"),
                usage.get("candidatesTokenCount"),
            )
            return ExtractionResult(extraction=extraction, raw=data, model=model)

        raise ExtractionError(f"Não consegui ler a nota agora ({last_problem}). Tente de novo em alguns minutos.")
