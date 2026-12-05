"""Carteira e metas em dados (dict) pro dashboard — os mesmos números de /carteira e /metas.

Só lê: política do banco + cotações em cache. Nada aqui sugere ativo; o dashboard mostra
a situação contra a política do casal.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.invest import repository as inv_repo
from app.invest.engine import PolicyError, months_until, required_monthly
from app.invest.policy import CLASS_NAMES, Policy, load_policy
from app.invest.prices import PriceInfo, latest_prices, latest_series
from app.models import InvHolding

ZERO = Decimal(0)


def _share(part: Decimal, whole: Optional[Decimal]) -> Optional[Decimal]:
    return (part / whole) if whole else None


def market(session: Session) -> tuple[dict[str, PriceInfo], dict[str, Decimal], Optional[Decimal]]:
    latest = latest_prices(session)
    fx = latest_series(session, "USDBRL")
    return latest, {code: info.price for code, info in latest.items()}, (fx[1] if fx else None)


def current_policy(session: Session) -> tuple[Policy, dict[str, Any], dict[str, PriceInfo]]:
    latest, prices, usd = market(session)
    data = inv_repo.policy_dict_from_db(session, prices, usd)
    if not data["objetivos"]:
        raise PolicyError("Nenhuma política cadastrada. Rode backend/scripts/carregar_politica.py primeiro.")
    return load_policy(data), data, latest


def outside_positions(
    session: Session, prices: dict[str, Decimal], usd: Optional[Decimal]
) -> list[tuple[str, Optional[Decimal]]]:
    """Posições sem objetivo (fora da política), em R$. None = sem cotação."""
    rows = session.query(InvHolding).filter(InvHolding.goal_id.is_(None)).all()
    out: dict[str, Optional[Decimal]] = {}
    for h in rows:
        a = h.asset
        fx = usd if a.currency == "USD" else Decimal(1)
        if h.quantity is not None and a.code in prices and fx is not None:
            value: Optional[Decimal] = h.quantity * prices[a.code] * fx
        elif h.manual_value is not None and fx is not None:
            value = h.manual_value * fx
        else:
            value = None
        if value == 0 or (value is None and not h.quantity):
            continue
        prev = out.get(a.code)
        out[a.code] = value if prev is None else (prev + value if value is not None else prev)
    return sorted(out.items())


def portfolio_view(
    policy: Policy, outside: list[tuple[str, Optional[Decimal]]], latest: dict[str, PriceInfo]
) -> dict[str, Any]:
    goals = sorted(policy.goals, key=lambda g: (g.priority, g.code))
    total = sum((g.current_value for g in goals), ZERO) + sum((v for _, v in outside if v), ZERO)
    used_dates = [latest[a.code].price_date for g in goals for a in g.assets if a.code in latest]
    out_goals = []
    for g in goals:
        value = g.current_value
        classes = []
        for cls, target in g.class_targets.items():
            cls_value = sum((a.value for a in g.assets if a.class_code == cls), ZERO)
            classes.append({
                "code": cls,
                "name": CLASS_NAMES.get(cls, cls),
                "value": cls_value,
                "share": _share(cls_value, value) or ZERO,
                "target": target,
            })
        out_goals.append({
            "code": g.code,
            "name": g.name,
            "kind": g.kind,
            "priority": g.priority,
            "value": value,
            "target_amount": g.target_amount,
            "progress": _share(value, g.target_amount),
            "classes": classes,
            "assets": [
                {"code": a.code, "class_code": a.class_code, "class_name": CLASS_NAMES.get(a.class_code, a.class_code),
                 "value": a.value}
                for a in sorted(g.assets, key=lambda a: -a.value)
            ],
        })
    return {
        "total": total,
        "goals": out_goals,
        "outside": [{"code": c, "value": v} for c, v in outside],
        "prices_from": min(used_dates) if used_dates else None,
        "prices_to": max(used_dates) if used_dates else None,
    }


def goals_view(policy: Policy, today: date) -> dict[str, Any]:
    out = []
    monthly_total = ZERO
    for g in sorted(policy.goals, key=lambda g: (g.priority, g.code)):
        cur = g.current_value
        item: dict[str, Any] = {
            "code": g.code, "name": g.name, "kind": g.kind, "value": cur,
            "target_amount": g.target_amount, "progress": _share(cur, g.target_amount),
        }
        if g.kind == "reserva":
            item["missing"] = max(ZERO, g.target_amount - cur) if g.target_amount else ZERO
        elif g.kind == "mensal":
            done = g.target_amount is not None and cur >= g.target_amount
            item["monthly_amount"] = g.monthly_amount
            item["done"] = done
            if not done and g.monthly_amount:
                monthly_total += g.monthly_amount
        elif g.kind == "datada":
            months = months_until(today, g.target_date)
            needed = required_monthly(g.target_amount, cur, months, g.expected_real_return_aa)
            monthly_total += needed
            item.update(target_date=g.target_date, months_left=months, needed_monthly=needed)
        elif g.income_yield_aa and g.target_amount:
            item["income_now"] = cur * g.income_yield_aa / 12
            item["income_goal"] = g.target_amount * g.income_yield_aa / 12
        out.append(item)
    return {"goals": out, "monthly_total": monthly_total}
