"""Textos de /carteira e /metas (report.py, sem I/O)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import yaml

from app.invest.policy import load_policy
from app.invest.report import format_goals, format_portfolio

from .conftest import ROOT


def example_policy():
    return load_policy(yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8")))


def test_portfolio_shows_goals_classes_and_outside():
    text = format_portfolio(example_policy(), outside=[("ACAO_C", Decimal("70")), ("XPTO", None)])
    assert "Carteira" in text
    assert "Reserva de emergência" in text
    assert "Independência financeira" in text
    assert "Renda fixa" in text and "(meta 35%)" in text
    assert "Fora da política" in text and "ACAO_C: R$ 70,00" in text
    assert "XPTO: sem cotação" in text


def test_portfolio_total_counts_every_goal():
    p = example_policy()
    total = sum(g.current_value for g in p.goals)
    from app.invest.report import brl

    assert brl(total) in format_portfolio(p, outside=[])


def test_goals_progress():
    text = format_goals(example_policy(), date(2026, 10, 23))
    assert "Reserva de emergência" in text and "faltam R$ 36.000,00" in text
    assert "Viagens" in text and "R$ 300,00/mês" in text
    assert "Entrada do imóvel" in text and "/mês até 12/2030" in text
    assert "renda" in text.lower()
    assert "Metas mensais e datadas pedem" in text


def test_goals_escape_html():
    p = example_policy()
    g = p.goals[0]
    from dataclasses import replace

    p.goals[0] = replace(g, name="Reserva <b>x</b>")
    assert "&lt;b&gt;" in format_goals(p, date(2026, 10, 23))
