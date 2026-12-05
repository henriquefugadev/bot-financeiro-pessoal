"""Política no banco: YAML -> banco -> Policy (tarefa 3 da I1)."""
from __future__ import annotations

import copy
import json
from datetime import date
from decimal import Decimal

import pytest
import yaml
from sqlalchemy import select

from app.db import session_scope
from app.invest import repository as inv_repo
from app.invest.engine import PolicyError, suggest
from app.invest.policy import load_policy
from app.models import InvAsset, InvGoal, InvHolding, InvSetting

from .conftest import ROOT

TODAY = date(2026, 10, 23)


@pytest.fixture
def example() -> dict:
    return yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))


def yaml_prices(data: dict) -> dict[str, Decimal]:
    """Cotações (na moeda do ativo) que o exemplo traz em 'preco'."""
    return {
        a["codigo"]: Decimal(str(a["preco"]))
        for g in data["objetivos"]
        for a in g.get("ativos") or []
        if a.get("preco") is not None
    }


def test_round_trip_gives_same_suggestion(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)

    with session_scope(sessions) as s:
        from_db = inv_repo.load_policy_from_db(s, yaml_prices(example), Decimal(str(example["dolar"])))
    from_yaml = load_policy(example)

    assert from_db.min_order == from_yaml.min_order
    assert from_db.monthly_expenses == from_yaml.monthly_expenses
    assert from_db.reinvest_goal == from_yaml.reinvest_goal
    for amount in (Decimal("1500"), Decimal("20000"), Decimal("87.30")):
        a = suggest(amount, from_db.goals, TODAY, from_db.min_order)
        b = suggest(amount, from_yaml.goals, TODAY, from_yaml.min_order)
        # o banco devolve as metas por código de classe; os números têm que ser os mesmos
        a.classes.sort(key=lambda c: (c.goal_code, c.class_code))
        b.classes.sort(key=lambda c: (c.goal_code, c.class_code))
        assert a == b


def test_upsert_twice_is_idempotent(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    with session_scope(sessions) as s:
        assert s.query(InvGoal).count() == len(example["objetivos"])
        n_assets = sum(len(g["ativos"]) for g in example["objetivos"])
        assert s.query(InvAsset).count() == n_assets
        assert s.query(InvHolding).count() == n_assets
        setting = s.scalar(select(InvSetting).where(InvSetting.key == "gasto_mensal"))
        assert json.loads(json.dumps(setting.value)) == "6000"


def test_without_positions_keeps_quantities(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    changed = copy.deepcopy(example)
    for g in changed["objetivos"]:
        for a in g["ativos"]:
            if "quantidade" in a:
                a["quantidade"] = 999
            if "valor" in a:
                a["valor"] = 999
        if g["codigo"] == "independencia":
            g["ativos"][1]["peso"] = 3  # ACAO_A
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, changed, with_positions=False)
    with session_scope(sessions) as s:
        acao_a = s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "ACAO_A").one()
        assert acao_a.quantity == Decimal("50")
        assert acao_a.weight == Decimal("3")
        btc = s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "BTC").one()
        assert btc.manual_value == Decimal("800")


def test_asset_metadata_is_inferred(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    with session_scope(sessions) as s:
        a = {x.code: x for x in s.query(InvAsset)}
        assert (a["BOVA11"].price_source, a["BOVA11"].market, a["BOVA11"].fractional) == ("brapi", "B3", False)
        assert (a["ETF_EUA"].price_source, a["ETF_EUA"].currency, a["ETF_EUA"].fractional) == ("yahoo", "USD", True)
        assert a["BTC"].price_source == "mercadobitcoin"
        assert a["TESOURO_IPCA"].price_source is None and a["TESOURO_IPCA"].is_generic


def test_removed_goal_is_deactivated_and_asset_leaves_policy(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    smaller = copy.deepcopy(example)
    smaller["objetivos"] = [g for g in smaller["objetivos"] if g["codigo"] != "imovel"]
    lt = next(g for g in smaller["objetivos"] if g["codigo"] == "independencia")
    lt["ativos"] = [a for a in lt["ativos"] if a["codigo"] != "FII_B"]
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, smaller, with_positions=False)
    with session_scope(sessions) as s:
        assert s.query(InvGoal).filter_by(code="imovel").one().active is False
        fii_b = s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "FII_B").one()
        assert fii_b.goal_id is None  # posição continua, mas fora da política
        assert fii_b.quantity == Decimal("4")
        policy = inv_repo.load_policy_from_db(s, yaml_prices(example), Decimal("5.40"))
        assert "imovel" not in [g.code for g in policy.goals]
        lt_goal = next(g for g in policy.goals if g.code == "independencia")
        assert "FII_B" not in [a.code for a in lt_goal.assets]


def test_quantity_without_price_or_manual_value_is_an_error(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    prices = yaml_prices(example)
    del prices["BOVA11"]
    with session_scope(sessions) as s:
        with pytest.raises(PolicyError, match="BOVA11"):
            inv_repo.load_policy_from_db(s, prices, Decimal("5.40"))


def test_snapshot_is_json_serializable(sessions, example):
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, example, with_positions=True)
    with session_scope(sessions) as s:
        data = inv_repo.policy_dict_from_db(s, yaml_prices(example), Decimal("5.40"))
    assert load_policy(json.loads(json.dumps(data))).goals == load_policy(data).goals
