"""Motor de aporte: dado o valor do aporte, a política e a posição atual,
diz quanto vai pra cada objetivo, classe e ativo.

Regras (detalhes em docs/2026-10-23-fase4-investimentos-design.md):

1. Objetivos são atendidos por ordem de prioridade.
   - reserva:     recebe o que falta pra completar, até `max_share` do aporte.
   - datada:      recebe o aporte mensal necessário pra bater o valor na data.
   - mensal:      recebe um valor fixo por mês (ex: R$ 200 pra viagem).
   - longo_prazo: recebe o que sobrar (no máximo um objetivo desse tipo).
   Se uma reserva incompleta leva o aporte inteiro, os objetivos seguintes ficam
   "aguardando" (não "em risco"); a datada mostra quanto vai precisar depois.
   Proventos reinvestidos (`reinvest`) não entram nessa fila: vão direto pro
   objetivo indicado (normalmente o de renda passiva), mesmo durante a reserva.
2. Dentro do objetivo o dinheiro vai pra classe e, depois, pro ativo que está
   mais abaixo da meta ("enchimento": o mais atrasado recebe até empatar com o
   segundo mais atrasado, e assim por diante). Nunca sugere venda.
3. Ordens menores que `min_order` são descartadas e o valor é redistribuído.
4. Ativo não fracionável vira quantidade inteira; o troco completa outra cota
   ou vai pra um ativo fracionável/sem cotação do mesmo objetivo; o que não
   couber em lugar nenhum volta como `leftover` (sobra pro próximo mês).

Nada aqui faz I/O: entra dataclass, sai dataclass.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Literal, Optional, Sequence

ZERO = Decimal("0")
ONE = Decimal("1")
CENT = Decimal("0.01")
QTY_STEP = Decimal("0.00000001")

GoalKind = Literal["reserva", "datada", "mensal", "longo_prazo"]
GOAL_KINDS = ("reserva", "datada", "mensal", "longo_prazo")


class PolicyError(ValueError):
    """Política inconsistente (metas que não somam 100%, objetivo sem ativo etc.)."""


# --------------------------------------------------------------------- entrada
@dataclass(frozen=True)
class AssetPosition:
    code: str
    class_code: str
    value: Decimal = ZERO             # valor atual em R$
    weight: Decimal = ONE             # peso relativo dentro da classe
    price: Optional[Decimal] = None   # cotação em R$; None = sugestão só em R$ (RF, genérico)
    fractional: bool = True           # False = só compra cota/ação inteira


@dataclass(frozen=True)
class Goal:
    code: str
    name: str
    kind: GoalKind
    priority: int
    assets: Sequence[AssetPosition]
    class_targets: dict[str, Decimal] = field(default_factory=dict)  # frações, somam 1
    target_amount: Optional[Decimal] = None
    target_date: Optional[date] = None
    expected_real_return_aa: Decimal = Decimal("0.04")
    max_share: Decimal = ONE          # fração máxima do aporte que o objetivo pode levar
    monthly_amount: Optional[Decimal] = None   # mensal: valor fixo por mês
    income_yield_aa: Optional[Decimal] = None  # longo_prazo: rendimento real usado na "renda equivalente"

    @property
    def current_value(self) -> Decimal:
        return sum((a.value for a in self.assets), ZERO)


# ---------------------------------------------------------------------- saída
@dataclass
class Order:
    goal_code: str
    class_code: str
    asset_code: str
    amount: Decimal                    # R$ que vai pra esse ativo
    quantity: Optional[Decimal] = None  # None quando o ativo não tem cotação
    price: Optional[Decimal] = None


@dataclass
class GoalResult:
    code: str
    name: str
    kind: GoalKind
    amount: Decimal                     # quanto do aporte foi pro objetivo
    current_value: Decimal
    target_amount: Optional[Decimal]
    needed: Optional[Decimal] = None    # reserva: quanto falta | datada: aporte mensal necessário
    at_risk: bool = False               # datada que não recebeu o necessário
    months_to_target: Optional[int] = None  # reserva/datada: meses até completar ou até a data
    waiting: bool = False                   # parado esperando a reserva completar
    needed_later: Optional[Decimal] = None  # datada parada: aporte mensal necessário depois da reserva
    income_yield_aa: Optional[Decimal] = None
    reinvested: Decimal = ZERO              # parte de `amount` que veio de proventos


@dataclass
class ClassResult:
    goal_code: str
    class_code: str
    target_pct: Decimal
    before_pct: Decimal
    after_pct: Decimal
    amount: Decimal


@dataclass
class Suggestion:
    amount: Decimal
    goals: list[GoalResult]
    orders: list[Order]
    classes: list[ClassResult]
    leftover: Decimal                   # troco que não coube em nenhuma ordem
    reinvested: Decimal = ZERO          # parte de `amount` que veio de proventos

    @property
    def new_money(self) -> Decimal:
        return self.amount - self.reinvested

    @property
    def invested(self) -> Decimal:
        return self.amount - self.leftover


# ------------------------------------------------------------ matemática base
def months_until(today: date, target: date) -> int:
    """Meses de calendário entre hoje e a data-alvo (pode ser negativo)."""
    return (target.year - today.year) * 12 + (target.month - today.month)


def required_monthly(target: Decimal, current: Decimal, months: int, real_return_aa: Decimal) -> Decimal:
    """Aporte mensal constante pra sair de `current` e chegar em `target` em `months` meses."""
    gap_now = target - current
    if gap_now <= 0:
        return ZERO
    if months <= 1:
        return gap_now.quantize(CENT)
    r = (1 + float(real_return_aa)) ** (1 / 12) - 1
    growth = (1 + r) ** months
    future_gap = float(target) - float(current) * growth
    if future_gap <= 0:
        return ZERO
    pmt = future_gap / months if r == 0 else future_gap * r / (growth - 1)
    return Decimal(str(pmt)).quantize(CENT)


def waterfill(deficits: dict[str, Decimal], amount: Decimal) -> dict[str, Decimal]:
    """Distribui `amount` reduzindo todos os déficits por um mesmo nível.

    O maior déficit recebe primeiro até empatar com o segundo, os dois sobem
    juntos até empatar com o terceiro, etc. É a divisão que deixa a carteira
    o mais perto possível da meta sem vender nada. Exige soma(déficits) >= amount.
    """
    items = sorted(deficits.values(), reverse=True)
    level = ZERO
    running = ZERO
    for i, d in enumerate(items, start=1):
        running += d
        level = (running - amount) / i
        nxt = items[i] if i < len(items) else ZERO
        if level >= nxt:
            break
    return {k: max(ZERO, d - level) for k, d in deficits.items()}


def allocate(
    current: dict[str, Decimal],
    targets: dict[str, Decimal],
    amount: Decimal,
    min_amount: Decimal = ZERO,
) -> dict[str, Decimal]:
    """Divide `amount` entre as chaves de `targets` (pesos relativos) sem vender nada.

    `current` pode ter chaves fora de `targets` (contam no total, nunca recebem).
    Fatias menores que `min_amount` são cortadas uma a uma (a menor primeiro) e
    o valor volta pras outras, até sobrar só fatia >= mínimo ou uma única chave.
    """
    weights_raw = {k: t for k, t in targets.items() if t > 0}
    wsum = sum(weights_raw.values(), ZERO)
    if amount <= 0 or wsum <= 0:
        return {}
    weights = {k: t / wsum for k, t in weights_raw.items()}
    total_after = sum(current.values(), ZERO) + amount
    deficits = {k: max(ZERO, w * total_after - current.get(k, ZERO)) for k, w in weights.items()}

    active = sorted(weights)
    while True:
        result = _fill({k: deficits[k] for k in active}, {k: weights[k] for k in active}, amount)
        small = [k for k in active if ZERO < result[k] < min_amount]
        if not small or len(active) == 1:
            return {k: v for k, v in result.items() if v > 0}
        active.remove(min(small, key=lambda k: (result[k], k)))


def _fill(deficits: dict[str, Decimal], weights: dict[str, Decimal], amount: Decimal) -> dict[str, Decimal]:
    total_deficit = sum(deficits.values(), ZERO)
    if total_deficit <= amount:
        # todo mundo chega na meta e ainda sobra: o resto vai na proporção da meta
        extra = amount - total_deficit
        wsum = sum(weights.values(), ZERO)
        return {k: deficits[k] + extra * weights[k] / wsum for k in deficits}
    return waterfill(deficits, amount)


def round_cents(parts: dict[str, Decimal], total: Decimal) -> dict[str, Decimal]:
    """Arredonda pra centavos mantendo a soma igual a `total` (maiores restos ganham o centavo)."""
    floored = {k: v.quantize(CENT, rounding=ROUND_DOWN) for k, v in parts.items()}
    missing = int(((total - sum(floored.values(), ZERO)) / CENT).to_integral_value())
    by_remainder = sorted(parts, key=lambda k: (parts[k] - floored[k], k), reverse=True)
    for k in by_remainder[: max(0, missing)]:
        floored[k] += CENT
    return {k: v for k, v in floored.items() if v > 0}


# --------------------------------------------------------------- validação
def validate(goals: Sequence[Goal]) -> None:
    codes = [g.code for g in goals]
    if len(set(codes)) != len(codes):
        raise PolicyError("Há objetivos com o mesmo código.")
    if sum(1 for g in goals if g.kind == "longo_prazo") > 1:
        raise PolicyError("Só pode existir um objetivo de longo prazo (ele recebe a sobra do aporte).")
    for g in goals:
        if g.kind not in GOAL_KINDS:
            raise PolicyError(f"{g.code}: tipo desconhecido '{g.kind}'.")
        if not g.assets:
            raise PolicyError(f"{g.code}: objetivo sem nenhum ativo (pode ser um genérico, ex: 'RF_VIAGEM').")
        if not (ZERO <= g.max_share <= ONE):
            raise PolicyError(f"{g.code}: max_share precisa estar entre 0 e 1.")
        if g.kind in ("reserva", "datada") and (g.target_amount is None or g.target_amount <= 0):
            raise PolicyError(f"{g.code}: objetivo do tipo {g.kind} precisa de valor-alvo.")
        if g.kind == "datada" and g.target_date is None:
            raise PolicyError(f"{g.code}: objetivo datado precisa de data-alvo.")
        if g.kind == "mensal" and (g.monthly_amount is None or g.monthly_amount <= 0):
            raise PolicyError(f"{g.code}: objetivo mensal precisa de aporte_mensal positivo.")
        codes_in_goal = [a.code for a in g.assets]
        if len(set(codes_in_goal)) != len(codes_in_goal):
            raise PolicyError(f"{g.code}: ativo repetido no mesmo objetivo.")
        for a in g.assets:
            if a.price is not None and a.price <= 0:
                raise PolicyError(f"{a.code}: cotação precisa ser positiva.")
            if a.weight < 0:
                raise PolicyError(f"{a.code}: peso não pode ser negativo.")
        if not any(a.weight > 0 for a in g.assets):
            raise PolicyError(f"{g.code}: todos os ativos estão com peso zero.")
        if g.class_targets:
            total = sum(g.class_targets.values(), ZERO)
            if abs(total - ONE) > Decimal("0.001"):
                raise PolicyError(f"{g.code}: metas por classe somam {total * 100:.1f}%, precisam somar 100%.")
            classes_with_assets = {a.class_code for a in g.assets}
            for a in g.assets:
                if a.class_code not in g.class_targets:
                    raise PolicyError(f"{g.code}: ativo {a.code} é da classe {a.class_code}, que não tem meta.")
            for cls, pct in g.class_targets.items():
                if pct < 0:
                    raise PolicyError(f"{g.code}: meta da classe {cls} não pode ser negativa.")
                if pct > 0 and cls not in classes_with_assets:
                    raise PolicyError(f"{g.code}: classe {cls} tem meta mas nenhum ativo cadastrado.")
                if pct > 0 and not any(a.weight > 0 for a in g.assets if a.class_code == cls):
                    raise PolicyError(f"{g.code}: todos os ativos da classe {cls} estão com peso zero.")
        elif g.kind == "longo_prazo":
            raise PolicyError(f"{g.code}: objetivo de longo prazo precisa de metas por classe.")


# ------------------------------------------------------------------ motor
def suggest(
    amount: Decimal,
    goals: Sequence[Goal],
    today: date,
    min_order: Decimal = Decimal("50"),
    reinvest: Optional[dict[str, Decimal]] = None,
) -> Suggestion:
    """Monta a sugestão de aporte. Ver docstring do módulo pras regras.

    `amount` é dinheiro novo (salário). `reinvest` é {código do objetivo: proventos}
    que voltam direto pro objetivo, sem passar pela fila de prioridades.
    """
    amount = Decimal(amount).quantize(CENT)
    validate(goals)
    reinvest = {k: Decimal(v).quantize(CENT) for k, v in (reinvest or {}).items()}
    known = {g.code for g in goals}
    for code, value in reinvest.items():
        if code not in known:
            raise PolicyError(f"Proventos pra reinvestir em '{code}', mas esse objetivo não existe.")
        if value < 0:
            raise PolicyError("Proventos a reinvestir não podem ser negativos.")
    total_reinvest = sum(reinvest.values(), ZERO)
    if amount < 0 or amount + total_reinvest <= 0:
        raise PolicyError("O valor do aporte precisa ser positivo.")

    remaining = amount
    goal_results: dict[str, GoalResult] = {}
    goal_amounts: dict[str, Decimal] = {}
    long_term: Optional[Goal] = None

    reserve_months: Optional[int] = None  # setado quando a reserva incompleta leva o aporte inteiro
    for g in sorted(goals, key=lambda g: (g.priority, g.code)):
        current = g.current_value
        res = GoalResult(g.code, g.name, g.kind, ZERO, current, g.target_amount, income_yield_aa=g.income_yield_aa)
        goal_results[g.code] = res
        if g.kind == "longo_prazo":
            long_term = g
            continue
        waiting = remaining <= 0 and reserve_months is not None
        cap = (amount * g.max_share).quantize(CENT, rounding=ROUND_DOWN)
        if g.kind == "reserva":
            needed = max(ZERO, g.target_amount - current)
        elif g.kind == "mensal":
            done = g.target_amount is not None and current >= g.target_amount
            needed = ZERO if done else g.monthly_amount
        else:
            months = months_until(today, g.target_date)
            res.months_to_target = months
            needed = required_monthly(g.target_amount, current, months, g.expected_real_return_aa)
            if waiting and needed > 0:
                res.needed_later = required_monthly(
                    g.target_amount, current, months - reserve_months, g.expected_real_return_aa
                )
        give = min(needed, remaining, cap).quantize(CENT, rounding=ROUND_DOWN)
        res.needed = needed
        res.amount = give
        res.waiting = waiting and needed > 0
        if g.kind in ("datada", "mensal"):
            res.at_risk = give < needed and not res.waiting
        goal_amounts[g.code] = give
        remaining -= give
        if g.kind == "reserva" and give > 0:
            res.months_to_target = math.ceil(needed / give)
            if give < needed and remaining <= 0:
                reserve_months = res.months_to_target

    if long_term is not None:
        lt = goal_results[long_term.code]
        if remaining > 0:
            lt.amount = remaining
            goal_amounts[long_term.code] = remaining
            remaining = ZERO
        else:
            lt.waiting = reserve_months is not None

    for code, value in reinvest.items():
        if value > 0:
            goal_results[code].amount += value
            goal_results[code].reinvested = value
            goal_amounts[code] = goal_amounts.get(code, ZERO) + value

    orders: list[Order] = []
    classes: list[ClassResult] = []
    leftover = remaining  # só sobra aqui se não existe objetivo de longo prazo
    by_code = {g.code: g for g in goals}
    for code, goal_amount in goal_amounts.items():
        if goal_amount <= 0:
            continue
        g_orders, g_classes, g_leftover = _goal_orders(by_code[code], goal_amount, min_order)
        orders += g_orders
        classes += g_classes
        leftover += g_leftover

    ordered_goals = [goal_results[g.code] for g in sorted(goals, key=lambda g: (g.priority, g.code))]
    return Suggestion(amount + total_reinvest, ordered_goals, orders, classes, leftover, total_reinvest)


def _goal_orders(goal: Goal, amount: Decimal, min_order: Decimal) -> tuple[list[Order], list[ClassResult], Decimal]:
    assets = {a.code: a for a in goal.assets}

    # 1) quanto vai pra cada ativo
    per_asset: dict[str, Decimal] = {}
    class_amounts: dict[str, Decimal] = {}
    if goal.class_targets:
        class_current: dict[str, Decimal] = {}
        for a in goal.assets:
            class_current[a.class_code] = class_current.get(a.class_code, ZERO) + a.value
        class_amounts = round_cents(allocate(class_current, goal.class_targets, amount, min_order), amount)
        for cls, cls_amount in class_amounts.items():
            members = [a for a in goal.assets if a.class_code == cls]
            split = allocate({a.code: a.value for a in members}, {a.code: a.weight for a in members}, cls_amount, min_order)
            per_asset.update(round_cents(split, cls_amount))
    else:
        split = allocate({a.code: a.value for a in goal.assets}, {a.code: a.weight for a in goal.assets}, amount, min_order)
        per_asset = round_cents(split, amount)

    # 2) vira ordem; ativo inteiro arredonda pra baixo e o troco vai pro bolo
    orders: dict[str, Order] = {}
    shortfall: dict[str, Decimal] = {}
    change = ZERO
    for code, value in per_asset.items():
        a = assets[code]
        if a.price is None:
            orders[code] = Order(goal.code, a.class_code, code, value)
        elif a.fractional:
            qty = (value / a.price).quantize(QTY_STEP, rounding=ROUND_DOWN)
            orders[code] = Order(goal.code, a.class_code, code, value, qty, a.price)
        else:
            qty = (value / a.price).to_integral_value(rounding=ROUND_DOWN)
            cost = (qty * a.price).quantize(CENT)
            change += value - cost
            shortfall[code] = value - cost
            if qty > 0:
                orders[code] = Order(goal.code, a.class_code, code, cost, qty, a.price)

    # 3) troco: completa a cota que mais ficou faltando, enquanto couber
    while True:
        affordable = [c for c in shortfall if assets[c].price <= change]
        if not affordable:
            break
        code = max(affordable, key=lambda c: (shortfall[c], c))
        a = assets[code]
        o = orders.get(code) or Order(goal.code, a.class_code, code, ZERO, ZERO, a.price)
        o.quantity += 1
        o.amount = (o.quantity * a.price).quantize(CENT)
        orders[code] = o
        change -= a.price
        shortfall[code] -= a.price

    # 4) o que restou vai pro maior ativo fracionável/sem cotação do objetivo
    if change > 0:
        flexible = [o for o in orders.values() if assets[o.asset_code].price is None or assets[o.asset_code].fractional]
        if flexible:
            target = max(flexible, key=lambda o: (o.amount, o.asset_code))
            target.amount += change
            if target.price is not None:
                target.quantity = (target.amount / target.price).quantize(QTY_STEP, rounding=ROUND_DOWN)
            change = ZERO

    # 5) resumo por classe (pra explicar o "por quê")
    class_results: list[ClassResult] = []
    if goal.class_targets:
        before_total = goal.current_value
        invested = sum((o.amount for o in orders.values()), ZERO)
        after_total = before_total + invested
        for cls, target_pct in goal.class_targets.items():
            before = sum((a.value for a in goal.assets if a.class_code == cls), ZERO)
            bought = sum((o.amount for o in orders.values() if o.class_code == cls), ZERO)
            class_results.append(
                ClassResult(
                    goal.code,
                    cls,
                    target_pct,
                    before / before_total if before_total else ZERO,
                    (before + bought) / after_total if after_total else ZERO,
                    bought,
                )
            )

    ordered = sorted(orders.values(), key=lambda o: (-o.amount, o.asset_code))
    return ordered, class_results, change
