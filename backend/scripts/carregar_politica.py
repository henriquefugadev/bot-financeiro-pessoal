"""Carrega a política (YAML) no banco: objetivos, metas por classe, ativos e pesos.

Uso (na raiz do repositório, com DATABASE_URL no .env):
    python backend/scripts/carregar_politica.py                  # politica.yaml, sem mexer nas posições
    python backend/scripts/carregar_politica.py --com-posicoes   # grava também quantidade/valor do arquivo
    python backend/scripts/carregar_politica.py outro.yaml
    python backend/scripts/carregar_politica.py --household <uuid>   # outra casa (padrão: a da família)

Sem --com-posicoes, só posições novas recebem a quantidade/valor do arquivo; as que
já existem ficam como estão (a verdade delas vem da planilha da B3, do /pos e do "fiz assim").
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

import _path  # noqa: F401
import yaml

from app.config import get_settings
from app.db import get_session_factory, session_scope
from app.invest import repository
from app.invest.engine import PolicyError
from app.models import FAMILY_HOUSEHOLD_ID, InvAsset, InvGoal, InvHolding
from app.tenant import tenant_factory

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Carrega a política no banco.")
    parser.add_argument("arquivo", nargs="?", type=Path, default=ROOT / "politica.yaml")
    parser.add_argument("--com-posicoes", action="store_true", help="sobrescreve quantidade/valor com os do arquivo")
    parser.add_argument("--household", type=uuid.UUID, default=FAMILY_HOUSEHOLD_ID,
                        help="casa que recebe a política (padrão: a da família)")
    args = parser.parse_args()

    if not args.arquivo.exists():
        print(f"Arquivo não encontrado: {args.arquivo}")
        return 1
    settings = get_settings()
    if not settings.database_url:
        print("DATABASE_URL não configurada no .env")
        return 1

    data = yaml.safe_load(args.arquivo.read_text(encoding="utf-8"))
    try:
        sessions = tenant_factory(get_session_factory(settings.database_url), args.household)
        with session_scope(sessions) as session:
            repository.upsert_policy(session, data, with_positions=args.com_posicoes)
            goals = session.query(InvGoal).filter_by(active=True).count()
            assets = session.query(InvAsset).count()
            outside = session.query(InvHolding).filter(InvHolding.goal_id.is_(None)).count()
    except PolicyError as exc:
        print(f"Problema na política ({args.arquivo.name}): {exc}")
        return 1

    print(f"Política carregada: {goals} objetivos ativos, {assets} ativos cadastrados.")
    print("Posições:", "atualizadas com o arquivo" if args.com_posicoes else "mantidas (só as novas vieram do arquivo)")
    if outside:
        print(f"⚠ {outside} posição(ões) sem objetivo (fora da política).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
