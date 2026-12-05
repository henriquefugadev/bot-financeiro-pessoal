"""Simula onde vai o próximo aporte, a partir da política em YAML (sem banco, sem bot).

Uso (na raiz do repositório):
    python backend/scripts/simular_aporte.py 1500
    python backend/scripts/simular_aporte.py 1500 --politica politica.yaml --data 2026-11-05
    python backend/scripts/simular_aporte.py 1500 --proventos 65.72   # reinveste os proventos do mês

A política real fica em politica.yaml (fora do git: o repositório é público).
Copie politica.example.yaml, preencha com os números de vocês e rode.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import _path  # noqa: F401
import yaml

from app.invest.engine import PolicyError, suggest
from app.invest.policy import load_policy
from app.invest.report import format_suggestion

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Simula a divisão de um aporte.")
    parser.add_argument("valor", type=Decimal, help="valor do aporte, ex: 1500")
    parser.add_argument("--politica", type=Path, default=None, help="arquivo YAML (padrão: politica.yaml)")
    parser.add_argument("--data", type=date.fromisoformat, default=date.today(), help="data de referência AAAA-MM-DD")
    parser.add_argument("--proventos", type=Decimal, default=Decimal(0),
                        help="proventos do mês a reinvestir (vão direto pro objetivo de renda passiva)")
    args = parser.parse_args()

    path = args.politica
    if path is None:
        path = ROOT / "politica.yaml"
        if not path.exists():
            path = ROOT / "politica.example.yaml"
            print("(usando politica.example.yaml — copie para politica.yaml e coloque os números de vocês)\n")

    try:
        policy = load_policy(yaml.safe_load(path.read_text(encoding="utf-8")))
        reinvest = {}
        if args.proventos > 0:
            if not policy.reinvest_goal:
                raise PolicyError("não há objetivo pra reinvestir proventos (defina 'reinvestir_proventos_em').")
            reinvest = {policy.reinvest_goal: args.proventos}
        result = suggest(args.valor, policy.goals, args.data, policy.min_order, reinvest)
    except PolicyError as exc:
        print(f"Problema na política ({path.name}): {exc}")
        return 1
    print(format_suggestion(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
