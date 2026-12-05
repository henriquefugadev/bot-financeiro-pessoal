"""Indexação e busca semântica de produtos (o "R" do RAG).

Escrita (indexar): cada nome de produto normalizado da casa vira um embedding e é
guardado em `product_embeddings` (uma linha por nome). Roda depois de salvar uma nota
e pelo script `reindexar_produtos.py` (backfill e o que tiver falhado).

Leitura (buscar): a pergunta ("cartela de ovo") vira um embedding e o Postgres devolve
os nomes mais próximos pela distância de cosseno (operador `<=>` do pgvector, com índice
HNSW). Com esses nomes, as métricas em `app/consumo.py` fazem a conta em SQL.

As consultas são ORM em `ProductEmbedding` (TenantScoped): o filtro da casa entra sozinho.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ProductEmbedding, ReceiptItem
from app.rag.embeddings import DOCUMENT, QUERY, Embedder, cosine_distance

logger = logging.getLogger(__name__)

# Acima desta distância o produto não é considerado "o mesmo assunto" da pergunta.
# Cada embedder traz a sua (`max_distance`), calibrada com tests/rag_golden.yaml
# (scripts/avaliar_rag.py); este é o padrão para quem não traz.
MAX_DISTANCE = 0.45
TOP_K = 8


@dataclass
class Match:
    key: str            # nome normalizado (o que liga com receipt_items.normalized_name)
    name: str           # como aparece na nota mais recente
    category: Optional[str]
    distance: float     # 0 = idêntico; quanto menor, mais parecido

    def as_dict(self) -> dict:
        return {"key": self.key, "name": self.name, "category": self.category,
                "distance": round(self.distance, 3)}


def document_text(key: str, category: Optional[str]) -> str:
    """Texto que vira embedding: o nome + a categoria do item, que dá contexto ao modelo
    ("LTE INTEG 1L" sozinho é obscuro; "... — categoria Laticínios" ajuda)."""
    return f"{key} — categoria {category}" if category else key


def _catalog(session: Session) -> dict[str, tuple[str, Optional[str]]]:
    """nome normalizado -> (nome mais recente na nota, categoria) de todos os itens da casa."""
    rows = session.execute(
        select(ReceiptItem.normalized_name, func.max(ReceiptItem.product_name), func.max(ReceiptItem.category))
        .where(ReceiptItem.normalized_name.is_not(None))
        .group_by(ReceiptItem.normalized_name)
    ).all()
    return {key: (name, cat) for key, name, cat in rows if key}


def missing_keys(session: Session, model: str) -> list[str]:
    """Nomes ainda sem embedding (ou com embedding de outro modelo)."""
    done = set(session.scalars(select(ProductEmbedding.normalized_name).where(ProductEmbedding.model == model)))
    return sorted(k for k in _catalog(session) if k not in done)


def index_products(session: Session, embedder: Embedder, keys: Optional[Sequence[str]] = None) -> int:
    """Gera e grava o embedding dos nomes (todos os que faltam, se `keys` for None)."""
    catalog = _catalog(session)
    keys = [k for k in (keys if keys is not None else missing_keys(session, embedder.model)) if k in catalog]
    if not keys:
        return 0
    vectors = embedder.embed([document_text(k, catalog[k][1]) for k in keys], DOCUMENT)
    existing = {e.normalized_name: e for e in session.scalars(
        select(ProductEmbedding).where(ProductEmbedding.normalized_name.in_(keys)))}
    for key, vector in zip(keys, vectors):
        row = existing.get(key)
        if row is None:
            session.add(ProductEmbedding(normalized_name=key, embedding=vector, model=embedder.model))
        else:
            row.embedding, row.model = vector, embedder.model
    session.flush()
    logger.info("RAG: %d produto(s) indexado(s) com %s", len(keys), embedder.model)
    return len(keys)


def search_products(session: Session, embedder: Embedder, query: str, k: int = TOP_K,
                    max_distance: Optional[float] = None) -> list[Match]:
    """Os `k` produtos mais parecidos com a pergunta, até `max_distance`."""
    if max_distance is None:
        max_distance = getattr(embedder, "max_distance", MAX_DISTANCE)
    query = " ".join((query or "").split())
    if not query:
        return []
    qvec = embedder.embed([query], QUERY)[0]
    catalog = _catalog(session)

    if session.get_bind().dialect.name == "postgresql":
        distance = ProductEmbedding.embedding.cosine_distance(qvec)
        rows = session.execute(
            select(ProductEmbedding.normalized_name, distance.label("distance"))
            .order_by(distance)
            .limit(k)
        ).all()
    else:  # SQLite dos testes: mesma conta, em Python
        rows = sorted(
            ((e.normalized_name, cosine_distance(qvec, e.embedding))
             for e in session.scalars(select(ProductEmbedding))),
            key=lambda r: r[1],
        )[:k]

    out = []
    for key, dist in rows:
        if dist > max_distance or key not in catalog:
            continue
        name, category = catalog[key]
        out.append(Match(key, name, category, float(dist)))
    return out


def lookup(session: Session, keys: Sequence[str]) -> list[Match]:
    """Os produtos exatos (sem busca), para quando o modelo já escolheu quais considerar."""
    catalog = _catalog(session)
    return [Match(k, catalog[k][0], catalog[k][1], 0.0) for k in dict.fromkeys(keys) if k in catalog]
