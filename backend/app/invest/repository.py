"""Política e posições no banco (tabelas inv_*).

O banco é a verdade; `politica.yaml` é só o formato de edição. Pra não ter duas
interpretações da política, `load_policy_from_db` remonta o mesmo dict do YAML a
partir do banco e passa pelo `load_policy` de sempre. O dict também serve de
snapshot da política em `inv_suggestions`.

Convenções: percentuais no banco são frações (0 a 1); no dict/YAML vão de 0 a 100.
`quantity`/`manual_value` ficam na moeda do ativo (igual ao YAML).
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.invest.engine import PolicyError
from app.invest.policy import WHOLE_UNITS_BY_DEFAULT, Policy, load_policy
from app.models import InvAccount, InvAsset, InvGoal, InvGoalClassTarget, InvHolding, InvSetting

HUNDRED = Decimal(100)

# Onde cada classe é cotada quando o YAML não diz `fonte`.
DEFAULT_SOURCE = {"ACOES_BR": "brapi", "FII": "brapi", "EXTERIOR": "yahoo", "CRIPTO": "mercadobitcoin"}
MARKET_BY_SOURCE = {"brapi": "B3", "yahoo": "US", "mercadobitcoin": "CRYPTO"}
# Conta padrão de cada mercado (pode trocar com `conta:` no ativo).
DEFAULT_ACCOUNT = {
    "B3": ("Inter", "Banco Inter", "b3"),
    "US": ("Inter Global", "Inter&Co Securities", "exterior"),
    "CRYPTO": ("Inter Cripto", "Banco Inter", "cripto"),
    None: ("Inter", "Banco Inter", "b3"),
}
SETTINGS_KEYS = {
    "gasto_mensal": "gasto_mensal",
    "aporte_minimo_por_ordem": "aporte_minimo_por_ordem",
    "reinvestir_proventos_em": "reinvestir_proventos_em",
}


def _d(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def _frac(value: Any, default: Any) -> Decimal:
    return Decimal(str(value if value is not None else default)) / HUNDRED


def _num(value: Optional[Decimal]) -> Optional[str]:
    """Decimal -> texto sem zeros à direita (JSON e YAML aceitam)."""
    if value is None:
        return None
    text = f"{value.normalize():f}"
    return text


# ------------------------------------------------------------------ gravação
def _price_source(raw: dict[str, Any], cls: str) -> Optional[str]:
    if "fonte" in raw:
        src = str(raw["fonte"] or "").strip().lower()
        if src in ("", "nenhuma", "manual"):
            return None
        if src not in MARKET_BY_SOURCE:
            raise PolicyError(f"{raw.get('codigo')}: fonte '{src}' desconhecida (use {', '.join(MARKET_BY_SOURCE)} ou nenhuma).")
        return src
    if raw.get("preco") is None and raw.get("quantidade") is None:
        return None  # genérico: só valor em R$ (RF, Tesouro, CDB)
    return DEFAULT_SOURCE.get(cls)


def _account(session: Session, cache: dict[str, InvAccount], name: Optional[str], market: Optional[str]) -> InvAccount:
    default_name, institution, kind = DEFAULT_ACCOUNT[market]
    name = name or default_name
    if name not in cache:
        acc = session.query(InvAccount).filter_by(name=name).one_or_none()
        if acc is None:
            # o tipo vem do mercado (conta de ativo B3 é b3, senão a planilha da B3 não a enxerga)
            acc = InvAccount(name=name, institution=institution if name == default_name else None, kind=kind)
            session.add(acc)
            session.flush()
        cache[name] = acc
    return cache[name]


def upsert_policy(session: Session, data: dict[str, Any], with_positions: bool) -> None:
    """Grava objetivos, metas por classe, ativos, holdings e pesos.

    Sem `with_positions`, não mexe em quantity/manual_value de posições que já
    existem. Objetivo que saiu do arquivo fica inativo; ativo que saiu fica com
    a posição guardada, mas sem objetivo ("fora da política").
    """
    load_policy(data)  # valida antes de gravar qualquer coisa
    now = datetime.now(timezone.utc)

    for yaml_key, key in SETTINGS_KEYS.items():
        # PK composta (household_id, key): a casa vem do filtro da sessão
        setting = session.scalar(select(InvSetting).where(InvSetting.key == key))
        value = data.get(yaml_key)
        value = None if value is None else str(value)
        if setting is None:
            session.add(InvSetting(key=key, value=value))
        else:
            setting.value = value

    goals_by_code = {g.code: g for g in session.query(InvGoal)}
    assets_by_code = {a.code: a for a in session.query(InvAsset)}
    accounts: dict[str, InvAccount] = {}
    seen_goals: set[str] = set()
    seen_holdings: set = set()

    for raw in data["objetivos"]:
        code = str(raw["codigo"]).strip()
        seen_goals.add(code)
        goal = goals_by_code.get(code)
        if goal is None:
            goal = InvGoal(code=code)
            session.add(goal)
            goals_by_code[code] = goal
        goal.name = str(raw.get("nome") or code)
        goal.kind = str(raw.get("tipo") or "").strip()
        goal.priority = int(raw.get("prioridade", 99))
        goal.target_amount = _d(raw.get("valor_alvo"))
        goal.months_of_expenses = _d(raw.get("meses_de_gasto"))
        goal.target_date = raw.get("data_alvo") if raw.get("data_alvo") else None
        if goal.target_date is not None and not hasattr(goal.target_date, "year"):
            goal.target_date = datetime.strptime(str(goal.target_date), "%Y-%m-%d").date()
        goal.monthly_amount = _d(raw.get("aporte_mensal"))
        goal.income_target_monthly = _d(raw.get("renda_mensal_alvo"))
        goal.income_yield_aa = (
            _frac(raw.get("rendimento_real_na_renda_aa"), 5) if raw.get("renda_mensal_alvo") is not None else None
        )
        goal.expected_real_return_aa = _frac(raw.get("retorno_real_aa"), 4)
        goal.max_share = _frac(raw.get("max_percentual_do_aporte"), 100)
        goal.active = True
        goal.class_targets = [
            InvGoalClassTarget(class_code=str(cls).upper(), target_pct=_frac(pct, 0))
            for cls, pct in (raw.get("classes") or {}).items()
        ]
        session.flush()

        for a in raw.get("ativos") or []:
            a_code = str(a["codigo"]).strip().upper()
            cls = str(a["classe"]).strip().upper()
            asset = assets_by_code.get(a_code)
            if asset is None:
                asset = InvAsset(code=a_code)
                session.add(asset)
                assets_by_code[a_code] = asset
            source = _price_source(a, cls)
            fractional = a.get("fracionavel")
            asset.name = a.get("nome") or asset.name
            asset.class_code = cls
            asset.currency = str(a.get("moeda", "BRL")).upper()
            asset.price_source = source
            # genérico que veio da planilha da B3 continua marcado como B3 (é zerado quando sai dela)
            asset.market = MARKET_BY_SOURCE.get(source) if source else ("B3" if asset.market == "B3" else None)
            asset.is_generic = source is None
            asset.fractional = bool(cls not in WHOLE_UNITS_BY_DEFAULT if fractional is None else fractional)
            session.flush()

            account = _account(session, accounts, a.get("conta"), asset.market)
            holding = session.query(InvHolding).filter_by(account_id=account.id, asset_id=asset.id).one_or_none()
            is_new = holding is None
            if is_new:
                holding = InvHolding(account_id=account.id, asset_id=asset.id)
                session.add(holding)
            holding.goal_id = goal.id
            holding.weight = Decimal(str(a.get("peso", 1)))
            if with_positions or is_new:
                holding.quantity = _d(a.get("quantidade"))
                holding.manual_value = _d(a.get("valor")) if a.get("quantidade") is None else None
                holding.value_updated_at = now
            session.flush()
            seen_holdings.add(holding.id)

    for code, goal in goals_by_code.items():
        if code not in seen_goals:
            goal.active = False
    for holding in session.query(InvHolding):
        if holding.id not in seen_holdings:
            holding.goal_id = None
    session.flush()


# ------------------------------------------------------------------- leitura
def _setting(session: Session, key: str) -> Any:
    s = session.scalar(select(InvSetting).where(InvSetting.key == key))
    return None if s is None else s.value


def policy_dict_from_db(
    session: Session, prices: dict[str, Decimal], usd_brl: Optional[Decimal]
) -> dict[str, Any]:
    """Monta a política no formato do YAML (JSON-serializável), com posições e cotações.

    `prices`: cotação por código de ativo, na moeda do ativo. Valor da posição =
    quantidade × cotação; sem cotação, usa manual_value.
    """
    data: dict[str, Any] = {
        "gasto_mensal": _setting(session, "gasto_mensal"),
        "dolar": _num(usd_brl),
        "aporte_minimo_por_ordem": _setting(session, "aporte_minimo_por_ordem") or "50",
        "objetivos": [],
    }
    if _setting(session, "reinvestir_proventos_em"):
        data["reinvestir_proventos_em"] = _setting(session, "reinvestir_proventos_em")

    goals = session.query(InvGoal).filter_by(active=True).order_by(InvGoal.priority, InvGoal.code).all()
    for g in goals:
        raw: dict[str, Any] = {
            "codigo": g.code,
            "nome": g.name,
            "tipo": g.kind,
            "prioridade": g.priority,
            "retorno_real_aa": _num(g.expected_real_return_aa * HUNDRED),
            "max_percentual_do_aporte": _num(g.max_share * HUNDRED),
        }
        optional = {
            "valor_alvo": _num(g.target_amount),
            "meses_de_gasto": _num(g.months_of_expenses),
            "data_alvo": g.target_date.isoformat() if g.target_date else None,
            "aporte_mensal": _num(g.monthly_amount),
            "renda_mensal_alvo": _num(g.income_target_monthly),
            "rendimento_real_na_renda_aa": _num(g.income_yield_aa * HUNDRED) if g.income_yield_aa is not None else None,
        }
        raw.update({k: v for k, v in optional.items() if v is not None})
        if g.class_targets:
            raw["classes"] = {t.class_code: _num(t.target_pct * HUNDRED) for t in g.class_targets}

        # soma posições do mesmo ativo em contas diferentes
        positions: dict[str, dict[str, Any]] = {}
        holdings = session.query(InvHolding).join(InvAsset).filter(InvHolding.goal_id == g.id).order_by(InvAsset.code)
        for h in holdings:
            p = positions.setdefault(h.asset.code, {"asset": h.asset, "weight": h.weight, "qty": None, "manual": None})
            if h.quantity is not None:
                p["qty"] = (p["qty"] or Decimal(0)) + h.quantity
            if h.manual_value is not None:
                p["manual"] = (p["manual"] or Decimal(0)) + h.manual_value

        raw["ativos"] = []
        for code, p in positions.items():
            asset: InvAsset = p["asset"]
            price = prices.get(code)
            item: dict[str, Any] = {
                "codigo": code,
                "classe": asset.class_code,
                "moeda": asset.currency,
                "peso": _num(p["weight"]),
                "fracionavel": asset.fractional,
            }
            if price is not None:
                item["preco"] = _num(price)
            if p["qty"] is not None and price is not None:
                item["quantidade"] = _num(p["qty"])
            elif p["manual"] is not None:
                item["valor"] = _num(p["manual"])
            elif p["qty"]:
                raise PolicyError(
                    f"{code}: tem {_num(p['qty'])} na posição mas nenhuma cotação nem valor manual. "
                    f"Tente de novo mais tarde ou informe o valor com /pos {code} R$VALOR."
                )
            else:
                item["valor"] = "0"
            raw["ativos"].append(item)
        data["objetivos"].append(raw)
    return data


def load_policy_from_db(session: Session, prices: dict[str, Decimal], usd_brl: Optional[Decimal]) -> Policy:
    return load_policy(policy_dict_from_db(session, prices, usd_brl))
