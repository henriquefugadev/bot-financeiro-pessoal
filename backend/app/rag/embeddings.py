"""Embeddings: texto -> vetor de números, onde textos parecidos ficam próximos.

`GeminiEmbedder` usa o gemini-embedding-001 (mesma chave do AI Studio da extração das
notas, tier gratuito). Tem dois "modos" (task type), que o modelo otimiza separado:
- RETRIEVAL_DOCUMENT para o que vai ser guardado (os nomes de produto)
- RETRIEVAL_QUERY para a pergunta do usuário

`HashEmbedder` é um embedder falso e determinístico (trigramas de letras), só para
testes e demo sem internet: aproxima nomes que compartilham pedaços de palavra.
"""
from __future__ import annotations

import hashlib
import logging
import math
from typing import Optional, Protocol, Sequence

import httpx

from app.models import EMBEDDING_DIM

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DOCUMENT, QUERY = "RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    model: str

    def embed(self, texts: Sequence[str], task: str) -> list[list[float]]:
        """Um vetor de EMBEDDING_DIM floats por texto, na mesma ordem."""
        ...


def normalize(vector: Sequence[float]) -> list[float]:
    """Comprimento 1 (norma L2). O Gemini só entrega normalizado na dimensão cheia (3072)."""
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def cosine_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """1 - cosseno: 0 = mesma direção. É o que o operador <=> do pgvector calcula."""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return 1.0 - dot / (na * nb)


class GeminiEmbedder:
    # distância máxima para considerar o produto relevante (calibrar com scripts/avaliar_rag.py)
    max_distance = 0.45

    def __init__(self, api_key: str, model: str = "gemini-embedding-001", dim: int = EMBEDDING_DIM,
                 client: Optional[httpx.Client] = None, timeout: float = 20.0, batch_size: int = 100) -> None:
        self.api_key = api_key
        self.model = model
        self.dim = dim
        self.batch_size = batch_size
        self.client = client or httpx.Client(timeout=timeout)

    def embed(self, texts: Sequence[str], task: str) -> list[list[float]]:
        if not self.api_key:
            raise EmbeddingError("GEMINI_API_KEY não configurada")
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            out += self._batch(list(texts[start : start + self.batch_size]), task)
        return out

    def _batch(self, texts: list[str], task: str) -> list[list[float]]:
        body = {
            "requests": [
                {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": task,
                    "outputDimensionality": self.dim,
                }
                for t in texts
            ]
        }
        url = f"{GEMINI_BASE_URL}/models/{self.model}:batchEmbedContents"
        try:
            resp = self.client.post(url, json=body, headers={"x-goog-api-key": self.api_key})
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"falha de rede no embedding: {exc}") from exc
        if resp.status_code >= 300:
            logger.error("embedding HTTP %s: %s", resp.status_code, resp.text[:300])
            raise EmbeddingError(f"embedding recusado (HTTP {resp.status_code})")
        vectors = [e.get("values") or [] for e in resp.json().get("embeddings") or []]
        if len(vectors) != len(texts) or any(len(v) != self.dim for v in vectors):
            raise EmbeddingError("resposta de embedding com tamanho inesperado")
        return [normalize(v) for v in vectors]


class HashEmbedder:
    """Falso, sem rede: cada trigrama de letras (sem acento, maiúsculo) soma 1 numa posição
    escolhida por hash. Nomes que dividem pedaços ("OVO", "OVOS") ficam próximos."""

    model = "hash-trigram-v1"
    max_distance = 0.8  # trigramas dão distâncias maiores que um modelo de verdade

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def embed(self, texts: Sequence[str], task: str) -> list[list[float]]:
        from app.repository import normalize_text

        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for word in normalize_text(text).split():
                padded = f" {word} "
                for i in range(len(padded) - 2):
                    h = int(hashlib.md5(padded[i : i + 3].encode()).hexdigest(), 16)
                    vec[h % self.dim] += 1.0
            out.append(normalize(vec))
        return out


def from_settings(settings) -> Optional[GeminiEmbedder]:
    """Embedder de produção, ou None se não houver chave do Gemini (RAG desligado)."""
    if not settings.gemini_api_key:
        return None
    return GeminiEmbedder(settings.gemini_api_key, settings.gemini_embedding_model)
