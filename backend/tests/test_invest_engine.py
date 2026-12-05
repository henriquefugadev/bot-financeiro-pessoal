"""Testes do motor de aporte (puro, sem banco). Rodam isolados:
    cd backend && python -m pytest tests/test_invest_engine.py -q
"""
from __future__ import annotations

import random
from datetime import date
from decimal import Decimal as D

import pytest

from app.invest.engine import (
    AssetPosition,
    Goal,
    PolicyError,
    allocate,
    months_until,
    required_monthly,
    round_cents,
    suggest,
    waterfill,
)
from app.invest.policy import load_policy
from app.invest.report import format_suggestion

TODAY = date(2026, 10, 23)
LONG_TARGETS = {"RF": D("0.35"), "ACOES_BR": D("0.25"), "FII": D("0.15"), "EXTERIOR": D("0.20"), "CRIPTO": D("0.05")}


def long_term(assets, priority=9):
    return Goal("independencia", "Independência financeira", "longo_prazo", priority, assets, LONG_TARGETS)


def reserve(value=D(0), target=D(36000), max_share=D(1)):
    return Goal("reserva", "Reserva", "reserva", 1, [AssetPosition("TESOURO_SELIC", "RF", value)],
                target_amount=target, max_share=max_share)


def portfolio():
    """Carteira fictícia de ~R$ 9 mil, pesada em ações e sem quase nada de RF."""
    return [
        AssetPosition("TESOURO_IPCA", "RF", D(500)),
        AssetPosition("ACAO_A", "ACOES_BR", D(1800), price=D("36.00"), fractional=False),
        AssetPosition("ACAO_B", "ACOES_BR", D(1200), price=D("52.00"), fractional=False),
        AssetPosition("BOVA11", "ACOES_BR", D(1300), price=D("130.00"), fractional=False),
        AssetPosition("FII_A", "FII", D(1500), price=D("9.80"), fractional=False),
        AssetPosition("FII_B", "FII", D(700), price=D("160.00"), fractional=False),
        AssetPosition("ETF_EUA", "EXTERIOR", D(1200), price=D("2900.00")),
        AssetPosition("BTC", "CRIPTO", D(800), price=D("600000")),
    ]


def total_out(s):
    return sum((o.amount for o in s.orders), D(0)) + s.leftover


# ------------------------------------------------------------- matemática
def test_months_until():
    assert months_until(TODAY, date(2027, 10, 1)) == 12
    assert months_until(TODAY, date(2026, 10, 30)) == 0
    assert months_until(TODAY, date(2026, 8, 1)) == -2


def test_required_monthly_without_return_is_simple_division():
    assert required_monthly(D(12000), D(0), 12, D(0)) == D("1000.00")


def test_required_monthly_with_return_is_smaller_and_zero_when_done():
    pmt = required_monthly(D(12000), D(0), 12, D("0.04"))
    assert D(970) < pmt < D(1000)
    assert required_monthly(D(12000), D(12000), 12, D("0.04")) == 0
    assert required_monthly(D(12000), D(2000), 0, D("0.04")) == D("10000.00")  # prazo chegou: tudo de uma vez


def test_waterfill_fills_biggest_gap_first():
    assert waterfill({"A": D(533), "B": D(233)}, D(300)) == {"A": D(300), "B": D(0)}
    out = waterfill({"A": D(500), "B": D(300), "C": D(0)}, D(400))
    assert out == {"A": D(300), "B": D(100), "C": D(0)}


def test_allocate_hits_target_exactly_when_nothing_is_overweight():
    out = allocate({"A": D(100), "B": D(100)}, {"A": D(1), "B": D(1)}, D(100))
    assert out == {"A": D(50), "B": D(50)}


def test_allocate_never_gives_to_overweight():
    out = allocate({"A": D(0), "B": D(1000)}, {"A": D(1), "B": D(1)}, D(100))
    assert out == {"A": D(100)}


def test_allocate_min_amount_concentrates_small_slices():
    out = allocate({"A": D(0), "B": D(0), "C": D(0)}, {"A": D(1), "B": D(1), "C": D(1)}, D(120), D(50))
    assert sorted(out.values()) == [D(60), D(60)]


def test_round_cents_keeps_total():
    parts = {"A": D(100) / 3, "B": D(100) / 3, "C": D(100) / 3}
    out = round_cents(parts, D(100))
    assert sum(out.values()) == D(100)


# ------------------------------------------------------------- objetivos
def test_no_reserve_takes_whole_contribution():
    s = suggest(D(1500), [reserve(), long_term(portfolio())], TODAY)
    res, lt = s.goals
    assert res.amount == D(1500) and lt.amount == 0
    assert res.months_to_target == 24  # 36.000 / 1.500
    assert [o.asset_code for o in s.orders] == ["TESOURO_SELIC"]


def test_reserve_cap_leaves_part_for_long_term():
    s = suggest(D(1500), [reserve(max_share=D("0.7")), long_term(portfolio())], TODAY)
    assert [g.amount for g in s.goals] == [D(1050), D(450)]
    assert total_out(s) == D(1500)


def test_complete_reserve_sends_everything_to_long_term():
    s = suggest(D(1500), [reserve(value=D(36000)), long_term(portfolio())], TODAY)
    assert s.goals[0].amount == 0 and s.goals[1].amount == D(1500)


def test_dated_goal_gets_required_monthly_and_flags_risk():
    trip = Goal("viagem", "Viagem", "datada", 2, [AssetPosition("RF_VIAGEM", "RF")],
                target_amount=D(12000), target_date=date(2027, 10, 1), expected_real_return_aa=D(0))
    s = suggest(D(1500), [reserve(value=D(36000)), trip, long_term(portfolio())], TODAY)
    assert s.goals[1].needed == D(1000) and s.goals[1].amount == D(1000) and not s.goals[1].at_risk
    assert s.goals[2].amount == D(500)

    s = suggest(D(1500), [reserve(max_share=D("0.8")), trip, long_term(portfolio())], TODAY)
    assert s.goals[1].amount == D(300) and s.goals[1].at_risk


# ------------------------------------------------------------- longo prazo
def test_long_term_goes_to_most_underweight_class():
    s = suggest(D(1500), [long_term(portfolio())], TODAY)
    by_class = {c.class_code: c for c in s.classes}
    # RF está em ~6% com meta de 35%: é a mais atrasada e leva quase tudo
    assert by_class["RF"].amount == max(c.amount for c in s.classes)
    assert by_class["ACOES_BR"].amount == 0  # já está acima da meta
    for c in s.classes:
        assert c.amount == 0 or c.before_pct < c.target_pct
    assert total_out(s) == D(1500)


def test_whole_units_and_change_handling():
    assets = [
        AssetPosition("FII_X", "FII", D(0), price=D("97.00"), fractional=False),
        AssetPosition("TESOURO", "RF", D(0)),
    ]
    g = Goal("lp", "LP", "longo_prazo", 9, assets, {"FII": D("0.5"), "RF": D("0.5")})
    s = suggest(D(300), [g], TODAY)
    fii = next(o for o in s.orders if o.asset_code == "FII_X")
    assert fii.quantity == 1 and fii.amount == D("97.00")
    rf = next(o for o in s.orders if o.asset_code == "TESOURO")
    assert rf.amount == D("203.00")  # 150 + troco de 53
    assert s.leftover == 0


def test_leftover_when_nothing_flexible():
    g = Goal("lp", "LP", "longo_prazo", 9,
             [AssetPosition("FII_X", "FII", D(0), price=D("97.00"), fractional=False)], {"FII": D(1)})
    s = suggest(D(250), [g], TODAY)
    assert s.orders[0].quantity == 2 and s.leftover == D("56.00")


def test_invariants_on_random_portfolios():
    rng = random.Random(42)
    for _ in range(300):
        assets = []
        for i, cls in enumerate(LONG_TARGETS):
            for j in range(rng.randint(1, 3)):
                whole = cls in ("ACOES_BR", "FII")
                price = D(rng.randint(5, 400)) if whole or rng.random() < 0.5 else None
                assets.append(AssetPosition(f"{cls}_{j}", cls, D(rng.randint(0, 5000)), D(rng.randint(1, 3)), price, not whole))
        amount = D(rng.randint(100, 5000))
        s = suggest(amount, [reserve(value=D(rng.randint(0, 40000))), long_term(assets)], TODAY,
                    min_order=D(rng.choice([0, 50, 100])))
        assert total_out(s) == amount
        assert all(o.amount > 0 for o in s.orders)
        for o in s.orders:
            if o.quantity is not None and o.asset_code.split("_")[0] in ("ACOES", "FII"):
                assert o.quantity == o.quantity.to_integral_value()
                assert o.amount == (o.quantity * o.price).quantize(D("0.01"))


# ------------------------------------------------------------- validação
@pytest.mark.parametrize(
    "goals, msg",
    [
        ([long_term([AssetPosition("X", "RF")])], "nenhum ativo"),  # classes com meta sem ativo
        ([Goal("lp", "LP", "longo_prazo", 9, [AssetPosition("X", "RF")], {"RF": D("0.9")})], "somam"),
        ([Goal("v", "V", "datada", 1, [AssetPosition("X", "RF")], target_amount=D(100))], "data-alvo"),
        ([Goal("r", "R", "reserva", 1, [])], "sem nenhum ativo"),
        ([long_term(portfolio()), long_term(portfolio(), 8)], "mesmo código"),
    ],
)
def test_invalid_policies(goals, msg):
    with pytest.raises(PolicyError, match=msg):
        suggest(D(1000), goals, TODAY)


# ------------------------------------------------------------- política (arquivo)
def test_load_policy_from_dict_and_report():
    data = {
        "gasto_mensal": 6000,
        "dolar": "5.40",
        "objetivos": [
            {"codigo": "reserva", "nome": "Reserva", "tipo": "reserva", "prioridade": 1, "meses_de_gasto": 6,
             "max_percentual_do_aporte": 70, "ativos": [{"codigo": "tesouro_selic", "classe": "RF"}]},
            {"codigo": "lp", "nome": "Independência", "tipo": "longo_prazo", "prioridade": 9,
             "classes": {"RF": 50, "EXTERIOR": 50},
             "ativos": [{"codigo": "TESOURO_IPCA", "classe": "RF", "valor": 1000},
                        {"codigo": "ETF_EUA", "classe": "EXTERIOR", "moeda": "USD", "quantidade": 1, "preco": 500}]},
        ],
    }
    policy = load_policy(data)
    reserve_goal, lp = policy.goals
    assert reserve_goal.target_amount == D(36000) and reserve_goal.max_share == D("0.7")
    etf = lp.assets[1]
    assert etf.price == D("2700.00") and etf.value == D("2700.00") and etf.fractional
    s = suggest(D(1500), policy.goals, TODAY, policy.min_order)
    text = format_suggestion(s)
    assert "Aporte de R$ 1.500,00" in text and "TESOURO_SELIC: R$ 1.050,00" in text


# ------------------------------------------------------------- aporte fixo, espera e renda passiva
def trip(priority=2, current=D(0)):
    return Goal("viagem", "Viagem", "mensal", priority, [AssetPosition("RF_VIAGEM", "RF", current)],
                monthly_amount=D(200))


def moto():
    return Goal("moto", "Moto", "datada", 3, [AssetPosition("RF_MOTO", "RF")],
                target_amount=D(20000), target_date=date(2030, 12, 1))


def test_monthly_goal_gets_fixed_amount():
    s = suggest(D(1500), [reserve(value=D(36000)), trip(), long_term(portfolio())], TODAY)
    assert s.goals[1].amount == D(200) and not s.goals[1].at_risk
    assert s.goals[2].amount == D(1300)


def test_goals_wait_while_reserve_takes_everything():
    s = suggest(D(1500), [reserve(target=D(18000)), trip(), moto(), long_term(portfolio())], TODAY)
    res, viagem, mt, lt = s.goals
    assert res.amount == D(1500) and res.months_to_target == 12
    assert viagem.amount == 0 and viagem.waiting and not viagem.at_risk
    assert mt.amount == 0 and mt.waiting and not mt.at_risk
    # out/2026 → dez/2030 = 50 meses; 12 de reserva → sobram 38 pra juntar 20 mil
    assert D(480) < mt.needed_later < D(530) and mt.needed_later > mt.needed
    assert lt.amount == 0 and lt.waiting
    text = format_suggestion(s)
    assert "aguardando a reserva" in text and "em risco" not in text


def test_after_reserve_everything_flows():
    s = suggest(D(1500), [reserve(value=D(18000), target=D(18000)), trip(), moto(), long_term(portfolio())], TODAY)
    _, viagem, mt, lt = s.goals
    assert viagem.amount == D(200) and not viagem.waiting
    assert mt.amount == mt.needed and not mt.waiting
    assert lt.amount == D(1500) - D(200) - mt.amount and not lt.waiting


def test_reserve_cap_below_100_does_not_mark_waiting():
    s = suggest(D(1500), [reserve(target=D(18000), max_share=D("0.9")), trip(), long_term(portfolio())], TODAY)
    viagem = s.goals[1]
    assert viagem.amount == D(150) and viagem.at_risk and not viagem.waiting


def test_monthly_goal_requires_amount():
    g = Goal("v", "V", "mensal", 2, [AssetPosition("X", "RF")])
    with pytest.raises(PolicyError, match="aporte_mensal"):
        suggest(D(100), [g], TODAY)


def test_passive_income_target_from_policy():
    data = {
        "objetivos": [
            {"codigo": "renda", "nome": "Renda passiva", "tipo": "longo_prazo", "prioridade": 9,
             "renda_mensal_alvo": 2500, "rendimento_real_na_renda_aa": 5,
             "classes": {"RF": 50, "FII": 50},
             "ativos": [{"codigo": "TESOURO_IPCA", "classe": "RF", "valor": 6000},
                        {"codigo": "FIIS", "classe": "FII", "valor": 6000}]},
            {"codigo": "viagem", "nome": "Viagem", "tipo": "mensal", "prioridade": 2, "aporte_mensal": 200,
             "ativos": [{"codigo": "RF_VIAGEM", "classe": "RF"}]},
        ]
    }
    policy = load_policy(data)
    lt = policy.goals[0]
    assert lt.target_amount == D(600000) and lt.income_yield_aa == D("0.05")
    text = format_suggestion(suggest(D(1500), policy.goals, TODAY))
    assert "patrimônio R$ 12.000,00 de R$ 600.000,00 (2%)" in text
    assert "~R$ 50,00/mês de R$ 2.500,00/mês" in text
    assert "valor fixo de R$ 200,00/mês" in text


# ------------------------------------------------------------- proventos reinvestidos
def test_dividends_go_to_long_term_even_while_reserve_takes_salary():
    goals = [reserve(target=D(18000)), trip(), long_term(portfolio())]
    s = suggest(D(1500), goals, TODAY, reinvest={"independencia": D("65.72")})
    res, viagem, lt = s.goals
    assert res.amount == D(1500) and viagem.waiting
    assert lt.amount == D("65.72") and lt.reinvested == D("65.72") and lt.waiting
    assert s.amount == D("1565.72") and s.new_money == D(1500) and s.reinvested == D("65.72")
    assert total_out(s) == D("1565.72")
    lt_orders = [o for o in s.orders if o.goal_code == "independencia"]
    assert len(lt_orders) == 1  # R$ 65 com ordem mínima de R$ 50 vira uma ordem só
    text = format_suggestion(s)
    assert "(R$ 1.500,00 novos + R$ 65,72 de proventos)" in text
    assert "aqui entram só os proventos (R$ 65,72)" in text


def test_dividends_add_to_long_term_after_reserve():
    s = suggest(D(1500), [reserve(value=D(36000)), long_term(portfolio())], TODAY,
                reinvest={"independencia": D(100)})
    lt = s.goals[1]
    assert lt.amount == D(1600) and lt.reinvested == D(100) and not lt.waiting
    assert "inclui R$ 100,00 de proventos reinvestidos" in format_suggestion(s)


def test_month_with_only_dividends():
    s = suggest(D(0), [reserve(), long_term(portfolio())], TODAY, reinvest={"independencia": D(80)})
    assert s.goals[0].amount == 0 and s.goals[1].amount == D(80) and total_out(s) == D(80)


def test_reinvest_into_unknown_goal_fails():
    with pytest.raises(PolicyError, match="não existe"):
        suggest(D(1500), [long_term(portfolio())], TODAY, reinvest={"xpto": D(10)})


def test_policy_reinvest_goal_defaults_to_long_term():
    data = {"objetivos": [
        {"codigo": "res", "tipo": "reserva", "prioridade": 1, "valor_alvo": 1000,
         "ativos": [{"codigo": "SELIC", "classe": "RF"}]},
        {"codigo": "renda", "tipo": "longo_prazo", "prioridade": 9, "classes": {"RF": 100},
         "ativos": [{"codigo": "IPCA", "classe": "RF"}]},
    ]}
    assert load_policy(data).reinvest_goal == "renda"
    data["reinvestir_proventos_em"] = "res"
    assert load_policy(data).reinvest_goal == "res"
    data["reinvestir_proventos_em"] = "nada"
    with pytest.raises(PolicyError, match="não existe"):
        load_policy(data)
