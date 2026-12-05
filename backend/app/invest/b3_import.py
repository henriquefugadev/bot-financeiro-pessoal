"""Planilha de posição da Área do Investidor da B3 (Extratos -> Posição -> Excel).

`parse_b3_positions` lê as abas que existirem (ações, BDR, ETF, fundos/FII,
renda fixa, Tesouro Direto) e acha as colunas pelo nome. Coluna obrigatória
faltando = erro dizendo qual (a B3 muda o formato de vez em quando).

CDB pós-fixado (CDI) do mesmo emissor vira uma linha só (`CDB_INTER_CDI`): o Inter
aplica cada crédito da conta num CDB novo, com código novo na B3, e são todos o
mesmo produto. CDB com outro indexador (IPCA, prefixado) tem vencimento que
importa, então mantém o código da B3.

`diff_positions` compara com as posições das contas B3 do banco (novas,
alteradas, zeradas e fora da política); `apply_positions` grava. Ativos fora da
B3 (Inter Global, cripto) e os genéricos da política não são tocados.
"""
from __future__ import annotations

import io
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional, Sequence

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.invest.policy import WHOLE_UNITS_BY_DEFAULT
from app.models import InvAccount, InvAsset, InvHolding

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# aba (normalizada) -> tipo
SHEET_KINDS = {
    "acoes": "acao",
    "bdr": "bdr",
    "etf": "etf",
    "fundo de investimento": "fii",
    "renda fixa": "renda_fixa",
    "tesouro direto": "tesouro",
    "emprestimos": "emprestimo",  # aluguel de ações: o que está emprestado (Doador) continua sendo nosso
}
LISTED = {"acao", "bdr", "etf", "fii", "emprestimo"}  # negociados em bolsa: cotação pela brapi
KIND_CLASS = {"emprestimo": "ACOES_BR", "acao": "ACOES_BR", "bdr": "EXTERIOR", "etf": "ACOES_BR", "fii": "FII", "renda_fixa": "RF", "tesouro": "RF"}

# Colunas por tipo: (nome do campo, nomes aceitos em ordem de preferência, obrigatória)
_LISTED_COLS = [
    ("code", ["Código de Negociação"], True),
    ("quantity", ["Quantidade"], True),
    ("value", ["Valor Atualizado"], True),
]
COLUMNS = {
    "acao": _LISTED_COLS,
    "bdr": _LISTED_COLS,
    "etf": _LISTED_COLS,
    "fii": _LISTED_COLS,
    "renda_fixa": [
        ("code", ["Código"], True),
        ("quantity", ["Quantidade"], True),
        ("value", ["Valor Atualizado CURVA", "Valor Atualizado MTM", "Valor Atualizado"], True),
    ],
    "emprestimo": [
        ("code", ["Produto"], True),  # "BOVA11 - ISHARES BOVA CI": o ticker é o que vem antes do " - "
        ("quantity", ["Quantidade"], True),
        ("value", ["Valor Atualizado"], True),
        ("side", ["Natureza"], True),
    ],
    "tesouro": [
        ("code", ["Produto"], True),
        ("quantity", ["Quantidade"], True),
        ("value", ["Valor Atualizado", "Valor líquido", "Valor bruto"], True),
    ],
}
OPTIONAL = [("institution", "Instituição"), ("name", "Produto"), ("issuer", "Emissor"), ("index", "Indexador")]
_ISSUER_NOISE = {"BANCO", "S/A", "SA", "S.A.", "S.A", "S", "A"}


class B3ImportError(ValueError):
    pass


@dataclass(frozen=True)
class B3Position:
    code: str
    kind: str  # acao | bdr | etf | fii | renda_fixa | tesouro
    quantity: Decimal
    value: Optional[Decimal]
    institution: Optional[str] = None
    name: Optional[str] = None


def _norm(text: Any) -> str:
    raw = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(raw.lower().split())


def _number(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).strip().replace("R$", "").strip()
    if text in ("", "-"):
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _grouped_cdb(name: Any, issuer: Any, index: Any) -> Optional[tuple[str, str]]:
    """(código, nome) da linha única dos CDBs CDI desse emissor; None = não agrupa."""
    if not str(name or "").upper().startswith("CDB") or _norm(index) != "di" or not issuer:
        return None
    issuer = " ".join(str(issuer).split()).upper()
    words = [w for w in issuer.replace("-", " ").split() if w not in _ISSUER_NOISE]
    slug = "_".join("".join(ch for ch in w if ch.isalnum()) for w in words).strip("_")
    return (f"CDB_{slug}_CDI", f"CDB {issuer} (CDI)") if slug else None


def _merge_grouped(positions: list[B3Position], grouped: set[str]) -> list[B3Position]:
    out: list[B3Position] = []
    seen: dict[str, int] = {}
    for p in positions:
        if p.code not in grouped or p.code not in seen:
            seen.setdefault(p.code, len(out))
            out.append(p)
            continue
        i = seen[p.code]
        prev = out[i]
        value = None if prev.value is None and p.value is None else (prev.value or 0) + (p.value or 0)
        out[i] = B3Position(p.code, p.kind, prev.quantity + p.quantity, value, prev.institution, prev.name)
    return out


def _sheet_positions(title: str, kind: str, rows: list[tuple]) -> list[B3Position]:
    header_idx = next((i for i, r in enumerate(rows[:10]) if any(_norm(c) == "produto" for c in r)), None)
    if header_idx is None:
        raise B3ImportError(f"Aba {title}: não achei a linha de cabeçalho (coluna 'Produto').")
    header = {_norm(c): i for i, c in enumerate(rows[header_idx]) if c is not None}

    cols: dict[str, list[int]] = {}
    for fld, names, required in COLUMNS[kind]:
        found = [header[_norm(n)] for n in names if _norm(n) in header]
        if not found and required:
            raise B3ImportError(
                f"Aba {title}: não achei a coluna '{names[0]}'. A B3 pode ter mudado o formato da planilha."
            )
        cols[fld] = found
    opt = {fld: header.get(_norm(name)) for fld, name in OPTIONAL}

    def cell(row: tuple, idx: Optional[int]) -> Any:
        return row[idx] if idx is not None and idx < len(row) else None

    out: list[B3Position] = []
    grouped: set[str] = set()
    for row in rows[header_idx + 1:]:
        name = cell(row, opt["name"])
        code = cell(row, cols["code"][0])
        if not name or not code or _norm(code) == "total":
            continue  # linha vazia ou de total
        if kind == "emprestimo":
            if _norm(cell(row, cols["side"][0])) != "doador":
                continue  # Tomador = ação de terceiros que pegamos emprestada, não é nossa
            code = str(code).split(" - ")[0]
        quantity = _number(cell(row, cols["quantity"][0]))
        if quantity is None:
            continue
        value = next((v for v in (_number(cell(row, i)) for i in cols["value"]) if v is not None), None)
        institution = cell(row, opt["institution"])
        if kind == "renda_fixa":
            group = _grouped_cdb(name, cell(row, opt["issuer"]), cell(row, opt["index"]))
            if group:
                code, name = group
                grouped.add(code)
        out.append(
            B3Position(
                code=" ".join(str(code).split()).upper(),
                kind=kind,
                quantity=quantity,
                value=value,
                institution=str(institution).strip() if institution else None,
                name=str(name).strip(),
            )
        )
    return _merge_grouped(out, grouped)


def parse_b3_positions(content: bytes) -> list[B3Position]:
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise B3ImportError("Não consegui abrir o arquivo. Mande o .xlsx da planilha de posição da B3.") from exc
    try:
        known = [(ws.title, SHEET_KINDS[_norm(ws.title)], ws) for ws in wb.worksheets if _norm(ws.title) in SHEET_KINDS]
        if not known:
            raise B3ImportError(
                "Não reconheci essa planilha como a planilha de posição da B3 "
                "(Área do Investidor → Extratos → Posição → baixar Excel)."
            )
        positions: list[B3Position] = []
        for title, kind, ws in known:
            ws.reset_dimensions()  # o export real da B3 vem com <dimension ref="A1"/>; sem isto só lê A1
            positions += _sheet_positions(title, kind, [tuple(r) for r in ws.iter_rows(values_only=True)])
        return positions
    finally:
        wb.close()


def positions_to_json(positions: Sequence[B3Position]) -> list[dict[str, Any]]:
    return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(p).items()} for p in positions]


def positions_from_json(data: Sequence[dict[str, Any]]) -> list[B3Position]:
    return [
        B3Position(
            code=d["code"], kind=d["kind"], quantity=Decimal(d["quantity"]),
            value=Decimal(d["value"]) if d.get("value") is not None else None,
            institution=d.get("institution"), name=d.get("name"),
        )
        for d in data
    ]


# ------------------------------------------------------------------- diff
@dataclass(frozen=True)
class PositionChange:
    code: str
    kind: Optional[str]
    old_quantity: Optional[Decimal]
    new_quantity: Decimal
    old_value: Optional[Decimal] = None
    new_value: Optional[Decimal] = None
    goal_code: Optional[str] = None


@dataclass
class PositionDiff:
    new: list[PositionChange] = field(default_factory=list)       # ativo da política sem posição na B3 ainda
    changed: list[PositionChange] = field(default_factory=list)
    zeroed: list[PositionChange] = field(default_factory=list)    # estava na B3 e sumiu da planilha
    outside: list[PositionChange] = field(default_factory=list)   # ativo não cadastrado na política
    unchanged: int = 0

    @property
    def empty(self) -> bool:
        return not (self.new or self.changed or self.zeroed or self.outside)


def _aggregate(positions: Sequence[B3Position]) -> dict[str, B3Position]:
    agg: dict[str, B3Position] = {}
    for p in positions:
        prev = agg.get(p.code)
        if prev is None:
            agg[p.code] = p
            continue
        value = None if prev.value is None and p.value is None else (prev.value or 0) + (p.value or 0)
        kind = p.kind if prev.kind == "emprestimo" else prev.kind  # a aba de origem diz a classe melhor
        agg[p.code] = B3Position(p.code, kind, prev.quantity + p.quantity, value, prev.institution, prev.name)
    return agg


def _b3_holdings(session: Session) -> dict[str, InvHolding]:
    rows = (
        session.query(InvHolding)
        .join(InvAccount, InvHolding.account_id == InvAccount.id)
        .filter(InvAccount.kind == "b3")
        .all()
    )
    return {h.asset.code: h for h in rows}


def _same(h: InvHolding, p: B3Position) -> bool:
    if (h.quantity or Decimal(0)) != p.quantity:
        return False
    if h.asset.price_source is None:  # sem cotação: o valor da planilha é o que conta
        return (h.manual_value or Decimal(0)) == (p.value or Decimal(0))
    return True


def _compute(session: Session, positions: Sequence[B3Position]):
    agg = _aggregate(positions)
    assets = {a.code: a for a in session.query(InvAsset)}
    holdings = _b3_holdings(session)
    diff = PositionDiff()
    plan: list[tuple[str, PositionChange, Optional[B3Position]]] = []

    for code, p in agg.items():
        asset = assets.get(code)
        h = holdings.get(code)
        if asset is None:
            ch = PositionChange(code, p.kind, None, p.quantity, None, p.value)
            diff.outside.append(ch)
            plan.append(("outside", ch, p))
        elif h is None:
            other = session.query(InvHolding).filter_by(asset_id=asset.id).filter(InvHolding.goal_id.isnot(None)).first()
            ch = PositionChange(code, p.kind, None, p.quantity, None, p.value,
                                other.goal.code if other and other.goal else None)
            diff.new.append(ch)
            plan.append(("new", ch, p))
        elif _same(h, p):
            diff.unchanged += 1
        else:
            ch = PositionChange(code, p.kind, h.quantity, p.quantity, h.manual_value, p.value,
                                h.goal.code if h.goal else None)
            diff.changed.append(ch)
            plan.append(("changed", ch, p))

    for code, h in sorted(holdings.items()):
        # só o que veio da B3 (market B3) pode ser zerado; genéricos da política têm outros códigos
        if code in agg or h.asset.market != "B3":
            continue
        if (h.quantity or 0) > 0 or (h.manual_value or 0) > 0:
            ch = PositionChange(code, None, h.quantity, Decimal(0), h.manual_value, Decimal(0) if h.manual_value else None,
                                h.goal.code if h.goal else None)
            diff.zeroed.append(ch)
            plan.append(("zeroed", ch, None))
    return diff, plan


def diff_positions(session: Session, positions: Sequence[B3Position]) -> PositionDiff:
    return _compute(session, positions)[0]


def _default_b3_account(session: Session) -> InvAccount:
    acc = session.query(InvAccount).filter_by(kind="b3").order_by(InvAccount.name).first()
    if acc is None:
        acc = InvAccount(name="Inter", institution="Banco Inter", kind="b3")
        session.add(acc)
        session.flush()
    return acc


def apply_positions(session: Session, positions: Sequence[B3Position]) -> PositionDiff:
    """Grava a planilha nas contas B3. Recalcula o diff na hora (o banco pode ter mudado)."""
    diff, plan = _compute(session, positions)
    now = datetime.now(timezone.utc)
    holdings = _b3_holdings(session)

    def set_position(h: InvHolding, p: B3Position) -> None:
        h.quantity = p.quantity
        if h.asset.price_source is None:
            h.manual_value = p.value
        h.value_updated_at = now

    for action, ch, p in plan:
        if action == "changed":
            set_position(holdings[ch.code], p)
        elif action == "zeroed":
            h = holdings[ch.code]
            h.quantity = Decimal(0)
            if h.manual_value is not None:
                h.manual_value = Decimal(0)
            h.value_updated_at = now
        else:
            asset = session.query(InvAsset).filter_by(code=ch.code).one_or_none()
            goal_id = None
            if asset is None:
                listed = p.kind in LISTED
                cls = KIND_CLASS[p.kind]
                asset = InvAsset(
                    code=ch.code, name=p.name, class_code=cls, market="B3", currency="BRL",
                    price_source="brapi" if listed else None, is_generic=not listed,
                    fractional=cls not in WHOLE_UNITS_BY_DEFAULT,
                )
                session.add(asset)
                session.flush()
            else:
                other = session.query(InvHolding).filter_by(asset_id=asset.id).filter(InvHolding.goal_id.isnot(None)).first()
                goal_id = other.goal_id if other else None
            h = InvHolding(account_id=_default_b3_account(session).id, asset_id=asset.id, goal_id=goal_id)
            session.add(h)
            session.flush()
            set_position(h, p)
    session.flush()
    return diff
