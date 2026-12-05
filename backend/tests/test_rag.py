"""RAG: indexação dos nomes de produto e busca por similaridade.

Roda em SQLite (distância calculada em Python) e, com TEST_DATABASE_URL, em Postgres
com pgvector de verdade (operador <=> e índice HNSW da 005)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
import yaml

from app import repository
from app.db import session_scope
from app.models import EMBEDDING_DIM, ProductEmbedding
from app.rag import index
from app.rag.embeddings import EmbeddingError, GeminiEmbedder, HashEmbedder, cosine_distance
from app.rag.vector import from_pg, to_pg
from app.schemas import ReceiptExtraction

from .conftest import ROOT


class CountingEmbedder(HashEmbedder):
    def __init__(self):
        super().__init__()
        self.calls = []

    def embed(self, texts, task):
        self.calls.append((list(texts), task))
        return super().embed(texts, task)


def save(s, names, store="MERCADO A", when=datetime(2026, 12, 1, 15, tzinfo=timezone.utc)):
    data = {"store_name": store, "items": [
        {"description": n, "quantity": 1, "unit_price": 10, "total_price": 10, "category": c} for n, c in names]}
    total = Decimal(10 * len(names))
    return repository.save_receipt(s, ReceiptExtraction.model_validate(data), purchased_at=when, items_sum=total,
                                   total_amount=total, confirmation_mode="auto", image_path=None, chat_id=None,
                                   model="t", raw=None)


CATALOG = [("OVO BCO EXT C/30", "Carnes e ovos"), ("ACHOC OVOMALTINE 400G", "Mercearia"),
           ("LEITE INTEG ITALAC 1L", "Laticínios"), ("CAFE PILAO TRAD 500G", "Mercearia")]


def test_vector_text_roundtrip():
    assert from_pg(to_pg([0.5, -1.0, 2.0])) == [0.5, -1.0, 2.0]
    assert from_pg("[]") == [] and to_pg(None) is None


def test_index_is_incremental(sessions):
    emb = CountingEmbedder()
    with session_scope(sessions) as s:
        save(s, CATALOG)
        assert index.index_products(s, emb) == 4
        assert index.index_products(s, emb) == 0  # nada novo
        save(s, [("OVO BCO EXT C/30", "Carnes e ovos"), ("PAO FRANCES KG", "Padaria")])
        assert index.index_products(s, emb) == 1  # só o pão é novo
    assert emb.calls[0][1] == "RETRIEVAL_DOCUMENT"
    assert "OVO BCO EXT C 30 — categoria Carnes e ovos" in emb.calls[0][0]
    with session_scope(sessions) as s:
        rows = s.query(ProductEmbedding).all()
        assert len(rows) == 5 and len(rows[0].embedding) == EMBEDDING_DIM


def test_search_finds_by_similarity(sessions):
    emb = HashEmbedder()
    with session_scope(sessions) as s:
        save(s, CATALOG)
        index.index_products(s, emb)
    with session_scope(sessions) as s:
        found = index.search_products(s, emb, "ovos")
        assert found[0].key == "OVO BCO EXT C 30" and found[0].distance < found[-1].distance
        assert found[0].name == "OVO BCO EXT C/30" and found[0].category == "Carnes e ovos"
        assert index.search_products(s, emb, "café", k=1)[0].key == "CAFE PILAO TRAD 500G"
        assert index.search_products(s, emb, "ovos", max_distance=0.0) == []
        assert index.search_products(s, emb, "   ") == []


def test_search_only_sees_own_household(sessions, sessions_b):
    emb = HashEmbedder()
    with session_scope(sessions) as s:
        save(s, CATALOG)
        index.index_products(s, emb)
    with session_scope(sessions_b) as s:
        assert index.search_products(s, emb, "ovos") == []
        assert index.missing_keys(s, emb.model) == []


def test_receipt_flow_indexes_after_saving(sessions, household_a, nota1):
    from app.config import get_settings
    from app.receipt_flow import ReceiptFlow

    from .test_bot import FakeExtractor, jpeg_bytes
    from .test_web_api import FakeStorage

    emb = CountingEmbedder()
    flow = ReceiptFlow(get_settings(), FakeExtractor(nota1), FakeStorage(), sessions, household_a, emb)
    out = flow.process(jpeg_bytes(), "image/jpeg", datetime(2026, 9, 1, 23, tzinfo=timezone.utc))
    assert out.status == "saved"
    with session_scope(sessions) as s:
        assert s.query(ProductEmbedding).count() == len({i.normalized_name for i in out.receipt.items})


def test_indexing_failure_does_not_lose_the_receipt(sessions, household_a, nota1):
    from app.config import get_settings
    from app.receipt_flow import ReceiptFlow

    from .test_bot import FakeExtractor, jpeg_bytes
    from .test_web_api import FakeStorage

    class Broken(HashEmbedder):
        def embed(self, texts, task):
            raise EmbeddingError("sem cota")

    flow = ReceiptFlow(get_settings(), FakeExtractor(nota1), FakeStorage(), sessions, household_a, Broken())
    assert flow.process(jpeg_bytes(), "image/jpeg", datetime(2026, 9, 1, 23, tzinfo=timezone.utc)).status == "saved"


def test_gemini_embedder_request_and_normalization():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = request.read()
        n = len(yaml.safe_load(seen["body"])["requests"])
        return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0] + [0.0] * (EMBEDDING_DIM - 2)}] * n})

    emb = GeminiEmbedder("k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    vecs = emb.embed(["ovo", "leite"], "RETRIEVAL_QUERY")
    assert seen["url"].endswith("/models/gemini-embedding-001:batchEmbedContents")
    body = yaml.safe_load(seen["body"])
    assert body["requests"][0]["taskType"] == "RETRIEVAL_QUERY"
    assert body["requests"][0]["outputDimensionality"] == EMBEDDING_DIM
    assert vecs[0][:2] == [0.6, 0.8]  # normalizado (norma 1)
    assert cosine_distance(vecs[0], vecs[1]) == pytest.approx(0.0)


def test_gemini_embedder_errors():
    bad = GeminiEmbedder("k", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))))
    with pytest.raises(EmbeddingError):
        bad.embed(["x"], "RETRIEVAL_QUERY")
    with pytest.raises(EmbeddingError):
        GeminiEmbedder("").embed(["x"], "RETRIEVAL_QUERY")


def test_golden_set_with_fake_embedder():
    """O avaliador roda ponta a ponta (com o embedder falso; o de verdade precisa de rede)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("avaliar_rag", ROOT / "backend" / "scripts" / "avaliar_rag.py")
    import sys

    sys.path.insert(0, str(ROOT / "backend" / "scripts"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    golden = yaml.safe_load(mod.GOLDEN.read_text(encoding="utf-8"))
    result = mod.evaluate(HashEmbedder(), golden, verbose=False)
    assert result["recall_at_k"] >= 0.8
