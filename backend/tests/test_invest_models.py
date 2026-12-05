"""Schema de investimentos (migração 002 / models.py)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import session_scope
from app.models import (
    InvAccount,
    InvAsset,
    InvGoal,
    InvGoalClassTarget,
    InvHolding,
    InvMarketSeries,
    InvPrice,
    InvSuggestion,
    InvTransaction,
)


def _seed(s):
    goal = InvGoal(code="independencia", name="Independência", kind="longo_prazo", priority=9)
    goal.class_targets = [InvGoalClassTarget(class_code="ACOES_BR", target_pct=Decimal("1"))]
    asset = InvAsset(code="BOVA11", class_code="ACOES_BR", market="B3", currency="BRL", price_source="brapi", fractional=False)
    account = InvAccount(name="Inter", institution="Banco Inter", kind="b3")
    s.add_all([goal, asset, account])
    s.flush()
    s.add(InvHolding(account_id=account.id, asset_id=asset.id, goal_id=goal.id, quantity=Decimal("10")))
    return goal, asset, account


def test_goal_asset_holding_round_trip(sessions):
    with session_scope(sessions) as s:
        _seed(s)

    with session_scope(sessions) as s:
        h = s.query(InvHolding).one()
        assert h.asset.code == "BOVA11"
        assert h.goal.code == "independencia"
        assert h.account.kind == "b3"
        assert h.quantity == Decimal("10")
        assert h.weight == Decimal("1")
        assert h.manual_value is None
        goal = s.query(InvGoal).one()
        assert goal.active is True
        assert [(t.class_code, t.target_pct) for t in goal.class_targets] == [("ACOES_BR", Decimal("1"))]


def test_prices_series_suggestion_and_transaction(sessions):
    with session_scope(sessions) as s:
        goal, asset, account = _seed(s)
        s.add(InvPrice(asset_id=asset.id, price_date=date(2026, 10, 22), close=Decimal("130.5"), currency="BRL", source="brapi"))
        s.add(InvMarketSeries(series="USDBRL", ref_date=date(2026, 10, 22), value=Decimal("5.0383")))
        sug = InvSuggestion(reference_date=date(2026, 10, 23), amount=Decimal("1500"), policy_snapshot={"a": 1}, result={"orders": []}, chat_id=111)
        s.add(sug)
        s.flush()
        s.add(
            InvTransaction(
                account_id=account.id, asset_id=asset.id, goal_id=goal.id, type="compra",
                quantity=Decimal("1"), unit_price=Decimal("130.5"), amount=Decimal("130.50"),
                source="sugestao", external_ref=f"{sug.id}:BOVA11",
            )
        )

    with session_scope(sessions) as s:
        assert s.query(InvPrice).one().close == Decimal("130.5")
        assert s.query(InvSuggestion).one().status == "sugerido"
        assert s.query(InvTransaction).one().currency == "BRL"


def test_goal_mensal_and_income_target_columns(sessions):
    with session_scope(sessions) as s:
        s.add(InvGoal(code="viagem", name="Viagens", kind="mensal", priority=2, monthly_amount=Decimal("300")))
        s.add(
            InvGoal(
                code="independencia", name="IF", kind="longo_prazo", priority=9,
                income_target_monthly=Decimal("4000"), income_yield_aa=Decimal("0.05"),
            )
        )
    with session_scope(sessions) as s:
        by_code = {g.code: g for g in s.query(InvGoal)}
        assert by_code["viagem"].monthly_amount == Decimal("300")
        assert by_code["independencia"].income_target_monthly == Decimal("4000")
        assert by_code["independencia"].income_yield_aa == Decimal("0.05")


def test_one_holding_per_account_and_asset(sessions):
    with pytest.raises(IntegrityError):
        with session_scope(sessions) as s:
            goal, asset, account = _seed(s)
            s.flush()
            s.add(InvHolding(account_id=account.id, asset_id=asset.id, goal_id=goal.id, quantity=Decimal("1")))


def test_transaction_external_ref_is_unique(sessions):
    with pytest.raises(IntegrityError):
        with session_scope(sessions) as s:
            goal, asset, account = _seed(s)
            for _ in range(2):
                s.add(InvTransaction(account_id=account.id, asset_id=asset.id, type="compra", amount=Decimal("1"), source="manual", external_ref="x"))
                s.flush()
