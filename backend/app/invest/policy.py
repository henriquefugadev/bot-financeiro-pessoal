"""Converte a política escrita pelo casal (dict vindo de YAML/JSON/banco) nos
objetos do motor. Sem I/O: quem lê o arquivo é o script/rota que chama.

Formato: ver politica.example.yaml na raiz do repositório.
Percentuais no arquivo vão de 0 a 100; no motor viram frações (0 a 1).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.invest.engine import AssetPosition, Goal, PolicyError

# Classes padrão. Ação BR e FII só compram unidade inteira (mercado fracionário = 1 ação).
CLASS_NAMES = {
    "RF": "Renda fixa",
    "ACOES_BR": "Ações BR",
    "FII": "FIIs",
    "EXTERIOR": "Exterior",
    "CRIPTO": "Cripto",
}
WHOLE_UNITS_BY_DEFAULT = {"ACOES_BR", "FII"}


@dataclass(frozen=True)
class Policy:
    goals: list[Goal]
    min_order: Decimal
    monthly_expenses: Optional[Decimal]
    usd_brl: Optional[Decimal]
    reinvest_goal: Optional[str] = None   # objetivo que recebe os proventos reinvestidos


def _dec(value: Any, field: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise PolicyError(f"Valor inválido em '{field}': {value!r}") from exc


def _pct(value: Any, field: str) -> Decimal:
    return _dec(value, field) / 100


def _date(value: Any, field: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise PolicyError(f"Data inválida em '{field}': {value!r} (use AAAA-MM-DD)") from exc


def _asset(raw: dict[str, Any], goal_code: str, usd_brl: Optional[Decimal]) -> AssetPosition:
    code = str(raw.get("codigo") or "").strip().upper()
    where = f"{goal_code}/{code or '?'}"
    if not code:
        raise PolicyError(f"{goal_code}: ativo sem 'codigo'.")
    cls = str(raw.get("classe") or "").strip().upper()
    if not cls:
        raise PolicyError(f"{where}: ativo sem 'classe'.")

    currency = str(raw.get("moeda", "BRL")).upper()
    fx = Decimal(1)
    if currency == "USD":
        if usd_brl is None:
            raise PolicyError(f"{where}: ativo em dólar, mas falta 'dolar' no topo do arquivo.")
        fx = usd_brl
    elif currency != "BRL":
        raise PolicyError(f"{where}: moeda {currency} não suportada (use BRL ou USD).")

    price = _dec(raw["preco"], f"{where}.preco") * fx if raw.get("preco") is not None else None
    if "valor" in raw and raw["valor"] is not None:
        value = _dec(raw["valor"], f"{where}.valor") * fx
    elif raw.get("quantidade") is not None:
        if price is None:
            raise PolicyError(f"{where}: informou 'quantidade' sem 'preco'.")
        value = _dec(raw["quantidade"], f"{where}.quantidade") * price
    else:
        value = Decimal(0)

    fractional = raw.get("fracionavel")
    if fractional is None:
        fractional = cls not in WHOLE_UNITS_BY_DEFAULT
    return AssetPosition(
        code=code,
        class_code=cls,
        value=value,
        weight=_dec(raw.get("peso", 1), f"{where}.peso"),
        price=price,
        fractional=bool(fractional),
    )


def load_policy(data: dict[str, Any]) -> Policy:
    if not isinstance(data, dict) or not data.get("objetivos"):
        raise PolicyError("Política sem 'objetivos'.")
    monthly = _dec(data["gasto_mensal"], "gasto_mensal") if data.get("gasto_mensal") is not None else None
    usd = _dec(data["dolar"], "dolar") if data.get("dolar") is not None else None
    min_order = _dec(data.get("aporte_minimo_por_ordem", 50), "aporte_minimo_por_ordem")

    goals: list[Goal] = []
    for raw in data["objetivos"]:
        code = str(raw.get("codigo") or "").strip()
        if not code:
            raise PolicyError("Objetivo sem 'codigo'.")
        kind = str(raw.get("tipo") or "").strip()

        target: Optional[Decimal] = None
        income_yield: Optional[Decimal] = None
        if raw.get("valor_alvo") is not None:
            target = _dec(raw["valor_alvo"], f"{code}.valor_alvo")
        elif raw.get("meses_de_gasto") is not None:
            if monthly is None:
                raise PolicyError(f"{code}: usa 'meses_de_gasto', mas falta 'gasto_mensal' no topo do arquivo.")
            target = _dec(raw["meses_de_gasto"], f"{code}.meses_de_gasto") * monthly
        if raw.get("renda_mensal_alvo") is not None:
            # renda passiva: patrimônio = renda anual / rendimento real que dá pra tirar por ano
            income_yield = _pct(raw.get("rendimento_real_na_renda_aa", 5), f"{code}.rendimento_real_na_renda_aa")
            if income_yield <= 0:
                raise PolicyError(f"{code}: rendimento_real_na_renda_aa precisa ser positivo.")
            if target is None:
                target = (_dec(raw["renda_mensal_alvo"], f"{code}.renda_mensal_alvo") * 12 / income_yield).quantize(Decimal("0.01"))

        goals.append(
            Goal(
                code=code,
                name=str(raw.get("nome") or code),
                kind=kind,  # type: ignore[arg-type]  (o motor valida)
                priority=int(raw.get("prioridade", 99)),
                assets=[_asset(a, code, usd) for a in raw.get("ativos") or []],
                class_targets={
                    str(cls).upper(): _pct(pct, f"{code}.classes.{cls}")
                    for cls, pct in (raw.get("classes") or {}).items()
                },
                target_amount=target,
                target_date=_date(raw["data_alvo"], f"{code}.data_alvo") if raw.get("data_alvo") else None,
                expected_real_return_aa=_pct(raw.get("retorno_real_aa", 4), f"{code}.retorno_real_aa"),
                max_share=_pct(raw.get("max_percentual_do_aporte", 100), f"{code}.max_percentual_do_aporte"),
                monthly_amount=_dec(raw["aporte_mensal"], f"{code}.aporte_mensal") if raw.get("aporte_mensal") is not None else None,
                income_yield_aa=income_yield,
            )
        )
    reinvest_goal = data.get("reinvestir_proventos_em")
    if reinvest_goal is None:
        long_term = [g.code for g in goals if g.kind == "longo_prazo"]
        reinvest_goal = long_term[0] if long_term else None
    elif str(reinvest_goal) not in {g.code for g in goals}:
        raise PolicyError(f"reinvestir_proventos_em: objetivo '{reinvest_goal}' não existe.")
    return Policy(goals=goals, min_order=min_order, monthly_expenses=monthly, usd_brl=usd,
                  reinvest_goal=str(reinvest_goal) if reinvest_goal else None)
