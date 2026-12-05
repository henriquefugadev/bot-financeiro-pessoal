"""Gera os embeddings dos produtos que ainda não têm (backfill do RAG), casa por casa.

Depois de salvar uma nota o backend já indexa os nomes novos; este script cobre a
primeira carga (notas antigas) e o que tiver falhado (ex.: cota do Gemini).

Uso (na raiz do repositório, com DATABASE_URL e GEMINI_API_KEY no .env):
    python backend/scripts/reindexar_produtos.py            # só os que faltam
    python backend/scripts/reindexar_produtos.py --tudo     # refaz todos (ex.: trocou o modelo)
"""
from __future__ import annotations

import argparse
import sys

import _path  # noqa: F401
from sqlalchemy import select

from app.config import get_settings
from app.db import get_session_factory, session_scope
from app.models import Household
from app.rag.embeddings import GeminiEmbedder
from app.rag.index import _catalog, index_products
from app.tenant import system_factory, tenant_factory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tudo", action="store_true", help="refaz o embedding de todos os produtos")
    args = parser.parse_args()
    s = get_settings()
    if not s.gemini_api_key:
        print("GEMINI_API_KEY não configurada")
        return 1
    embedder = GeminiEmbedder(s.gemini_api_key, s.gemini_embedding_model)
    base = get_session_factory(s.database_url)
    with session_scope(system_factory(base)) as session:
        households = session.execute(select(Household.id, Household.name)).all()
    for hid, name in households:
        with session_scope(tenant_factory(base, hid)) as session:
            keys = sorted(_catalog(session)) if args.tudo else None
            n = index_products(session, embedder, keys)
        print(f"{name}: {n} produto(s) indexado(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
