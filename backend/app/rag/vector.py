"""Coluna `vector(N)` do pgvector, sem depender do pacote `pgvector` (que puxa numpy).

O Postgres troca vetores como texto: '[0.1,0.2,...]'. Aqui só convertemos
lista de float <-> esse texto e expomos o operador de distância de cosseno (`<=>`).
No SQLite dos testes a coluna vira texto com o mesmo formato.
"""
from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import Float
from sqlalchemy.types import UserDefinedType


def to_pg(values: Optional[Sequence[float]]) -> Optional[str]:
    if values is None:
        return None
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def from_pg(text: Optional[str]) -> Optional[list[float]]:
    if text is None:
        return None
    if isinstance(text, (list, tuple)):
        return [float(v) for v in text]
    inner = text.strip().strip("[]")
    return [float(v) for v in inner.split(",")] if inner else []


class Vector(UserDefinedType):
    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw) -> str:
        return f"vector({self.dim})"

    def bind_processor(self, dialect):
        return to_pg

    def result_processor(self, dialect, coltype):
        return from_pg

    class comparator_factory(UserDefinedType.Comparator):
        def cosine_distance(self, other):
            """`embedding <=> :q` — 0 = mesma direção, 2 = oposto."""
            return self.op("<=>", return_type=Float)(other)
