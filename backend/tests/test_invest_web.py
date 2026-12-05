"""Carteira/metas em dados pro dashboard: precisam bater com /carteira e /metas."""
from datetime import date
from decimal import Decimal

import yaml

from app.invest.policy import load_policy
from app.invest.web import goals_view, portfolio_view

from .conftest import ROOT


def example_policy():
    return load_policy(yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8")))


def test_portfolio_view_totals_and_classes():
    p = example_policy()
    view = portfolio_view(p, outside=[("ACAO_C", Decimal("70")), ("XPTO", None)], latest={})
    assert view["total"] == sum(g.current_value for g in p.goals) + Decimal("70")
    names = [g["name"] for g in view["goals"]]
    assert "Reserva de emergência" in names and "Independência financeira" in names
    g = next(g for g in view["goals"] if g["classes"])
    assert abs(sum(c["target"] for c in g["classes"]) - 1) < Decimal("0.0001")
    if g["value"]:
        assert abs(sum(c["share"] for c in g["classes"]) - 1) < Decimal("0.0001")
    assert view["outside"] == [{"code": "ACAO_C", "value": Decimal("70")}, {"code": "XPTO", "value": None}]


def test_goals_view_matches_bot_numbers():
    view = goals_view(example_policy(), date(2026, 10, 23))
    by_name = {g["name"]: g for g in view["goals"]}
    assert by_name["Reserva de emergência"]["missing"] == Decimal("36000")
    assert by_name["Viagens"]["monthly_amount"] == Decimal("300")
    imovel = by_name["Entrada do imóvel"]
    assert imovel["target_date"].year == 2030 and imovel["needed_monthly"] > 0
    assert view["monthly_total"] >= Decimal("300") + imovel["needed_monthly"]
