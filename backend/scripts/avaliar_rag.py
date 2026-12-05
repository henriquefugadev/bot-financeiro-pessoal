"""Mede a qualidade da busca semântica com o conjunto de tests/rag_golden.yaml.

Para cada pergunta: gera o embedding, ordena o catálogo pela distância de cosseno
(a mesma conta do operador <=> do pgvector) e confere se os produtos esperados
estão entre os K primeiros.

Métricas:
- recall@K: fração dos produtos esperados que apareceram no top K
- MRR: média de 1/posição do primeiro acerto (1 = acertou de primeira)
- distâncias dos acertos x dos não-relevantes: ajudam a escolher MAX_DISTANCE (app/rag/index.py)

Uso:
    python backend/scripts/avaliar_rag.py            # gemini-embedding-001 (GEMINI_API_KEY no .env)
    python backend/scripts/avaliar_rag.py --falso    # embedder falso, sem rede
"""
from __future__ import annotations

import argparse
import statistics
import sys

from pathlib import Path

import _path  # noqa: F401  (põe backend/ no sys.path)
import yaml

from app.config import get_settings
from app.rag.embeddings import DOCUMENT, QUERY, GeminiEmbedder, HashEmbedder, cosine_distance
from app.rag.index import document_text
from app.repository import normalize_product_name

GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "rag_golden.yaml"


def evaluate(embedder, golden: dict, k: int = 5, verbose: bool = True) -> dict:
    catalog = [(normalize_product_name(c["nome"]), c.get("categoria")) for c in golden["catalogo"]]
    doc_vecs = embedder.embed([document_text(key, cat) for key, cat in catalog], DOCUMENT)
    questions = golden["perguntas"]
    q_vecs = embedder.embed([q["pergunta"] for q in questions], QUERY)

    recalls, rr, hit_d, miss_d = [], [], [], []
    for q, qv in zip(questions, q_vecs):
        expected = {normalize_product_name(e) for e in q["esperados"]}
        ranked = sorted(((cosine_distance(qv, dv), key) for (key, _), dv in zip(catalog, doc_vecs)))
        top = [key for _, key in ranked[:k]]
        found = expected & set(top)
        recalls.append(len(found) / len(expected))
        first = next((i for i, key in enumerate(top, 1) if key in expected), None)
        rr.append(1 / first if first else 0.0)
        hit_d += [d for d, key in ranked if key in expected]
        miss_d += [d for d, key in ranked[:k] if key not in expected]
        if verbose:
            mark = "OK " if len(found) == len(expected) else "-- "
            print(f"{mark} {q['pergunta']:<20} top1={ranked[0][1]!r} ({ranked[0][0]:.3f})"
                  + ("" if found == expected else f"  faltou: {sorted(expected - found)}"))
    out = {
        "recall_at_k": statistics.mean(recalls),
        "mrr": statistics.mean(rr),
        "hit_distance_max": max(hit_d),
        "hit_distance_median": statistics.median(hit_d),
        "miss_distance_median": statistics.median(miss_d) if miss_d else None,
    }
    if verbose:
        print(f"\nrecall@{k} = {out['recall_at_k']:.2f}   MRR = {out['mrr']:.2f}")
        print(f"distância dos esperados: mediana {out['hit_distance_median']:.3f}, máx {out['hit_distance_max']:.3f}")
        if out["miss_distance_median"] is not None:
            print(f"distância dos não-relevantes no top {k}: mediana {out['miss_distance_median']:.3f}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--falso", action="store_true", help="embedder falso (sem rede)")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()
    golden = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    if args.falso:
        embedder = HashEmbedder()
    else:
        s = get_settings()
        if not s.gemini_api_key:
            print("GEMINI_API_KEY não configurada (use --falso para rodar sem rede)")
            return 1
        embedder = GeminiEmbedder(s.gemini_api_key, s.gemini_embedding_model)
    print(f"modelo: {embedder.model}\n")
    evaluate(embedder, golden, k=args.k)
    return 0


if __name__ == "__main__":
    sys.exit(main())
