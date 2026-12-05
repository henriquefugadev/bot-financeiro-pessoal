"""Planilha de posição da B3 (tarefa 5 da I1). Fixture sintética: tests/fixtures/make_b3_fixture.py."""
from __future__ import annotations

import io
from decimal import Decimal

import pytest
import yaml
from openpyxl import Workbook, load_workbook

from app.db import session_scope
from app.invest import repository as inv_repo
from app.invest.b3_import import (
    B3ImportError,
    B3Position,
    apply_positions,
    diff_positions,
    parse_b3_positions,
    positions_from_json,
    positions_to_json,
)
from app.models import InvAccount, InvAsset, InvHolding

from .conftest import FIXTURES, ROOT


@pytest.fixture
def xlsx() -> bytes:
    return (FIXTURES / "b3_posicao.xlsx").read_bytes()


@pytest.fixture
def seeded(sessions):
    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, data, with_positions=True)
    return sessions


def by_code(positions):
    return {p.code: p for p in positions}


# ----------------------------------------------------------------- parser
def test_parses_every_sheet_and_skips_totals(xlsx):
    pos = by_code(parse_b3_positions(xlsx))
    assert set(pos) == {"ACAO_A", "ACAO_B", "ACAO_C", "BOVA11", "FII_A", "CDB_FICTICIO_CDI", "TESOURO IPCA+ 2035"}
    assert pos["ACAO_B"] == B3Position("ACAO_B", "acao", Decimal("25"), Decimal("1300"), "BANCO INTER S.A.",
                                       "ACAO_B - EMPRESA FICTICIA B S.A.")
    assert pos["BOVA11"].kind == "etf"
    assert pos["FII_A"].kind == "fii"
    assert pos["CDB_FICTICIO_CDI"].kind == "renda_fixa"
    assert pos["CDB_FICTICIO_CDI"].value == Decimal("2104.6")  # valor na curva
    assert pos["TESOURO IPCA+ 2035"].quantity == Decimal("0.31")


def _workbook_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_cdbs_pos_fixados_do_mesmo_emissor_viram_uma_linha(xlsx):
    # O Inter aplica cada crédito da conta num CDB novo: dezenas de códigos que são o mesmo produto.
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb["Renda Fixa"]
    header = [c.value for c in ws[1]]
    template = [c.value for c in ws[2]]

    def row(code, index, value, issuer="BANCO FICTICIO S.A."):
        r = list(template)
        r[header.index("Emissor")] = issuer
        r[header.index("Produto")] = f"CDB - {issuer}"
        r[header.index("Código")] = code
        r[header.index("Indexador")] = index
        r[header.index("Valor Atualizado CURVA")] = value
        return r

    for r in (row("CDBA2693NDE", "DI", 4.11), row("CDB926EZ9M3", "DI", 67.77),
              row("CDBA26IPCA1", "IPCA", 500), row("CDBA26OUTRO", "DI", 10, issuer="BANCO OUTRO S/A")):
        ws.append(r)
    pos = parse_b3_positions(_workbook_bytes(wb))
    rf = {p.code: p for p in pos if p.kind == "renda_fixa"}
    assert set(rf) == {"CDB_FICTICIO_CDI", "CDB_OUTRO_CDI", "CDBA26IPCA1"}  # IPCA tem vencimento: fica separado
    assert rf["CDB_FICTICIO_CDI"].value == Decimal("2104.6") + Decimal("4.11") + Decimal("67.77")
    assert rf["CDB_FICTICIO_CDI"].name == "CDB BANCO FICTICIO S.A. (CDI)"


def test_columns_are_found_by_name_not_position(xlsx):
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb["Acoes"]
    ws.move_range("A1:N10", cols=2)  # duas colunas vazias antes de tudo
    pos = by_code(parse_b3_positions(_workbook_bytes(wb)))
    assert pos["ACAO_A"].quantity == Decimal("50")


def test_missing_required_column_says_which(xlsx):
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb["ETF"]
    for cell in ws[1]:
        if cell.value == "Quantidade":
            cell.value = "Qtde"
    with pytest.raises(B3ImportError, match=r"ETF.*Quantidade"):
        parse_b3_positions(_workbook_bytes(wb))


def test_not_a_b3_file():
    wb = Workbook()
    wb.active.append(["qualquer", "coisa"])
    with pytest.raises(B3ImportError, match="planilha de posição da B3"):
        parse_b3_positions(_workbook_bytes(wb))
    with pytest.raises(B3ImportError):
        parse_b3_positions(b"isso nao e um xlsx")


def test_json_round_trip(xlsx):
    pos = parse_b3_positions(xlsx)
    assert positions_from_json(positions_to_json(pos)) == pos


# ------------------------------------------------------------------- diff
def test_diff_against_policy(seeded, xlsx):
    with session_scope(seeded) as s:
        d = diff_positions(s, parse_b3_positions(xlsx))
    changed = {c.code: (c.old_quantity, c.new_quantity) for c in d.changed}
    assert changed == {"ACAO_B": (Decimal("23"), Decimal("25")), "BOVA11": (Decimal("10"), Decimal("12"))}
    assert [z.code for z in d.zeroed] == ["FII_B"]  # sumiu da planilha
    assert sorted(o.code for o in d.outside) == ["ACAO_C", "CDB_FICTICIO_CDI", "TESOURO IPCA+ 2035"]
    assert d.unchanged == 2  # ACAO_A, FII_A
    # nada fora da B3 entra no diff: ETF_EUA, BTC e os genéricos de RF
    touched = {c.code for c in d.changed + d.zeroed + d.outside + d.new}
    assert touched.isdisjoint({"ETF_EUA", "BTC", "TESOURO_IPCA", "TESOURO_SELIC", "RF_VIAGEM", "RF_IMOVEL"})


def test_apply_updates_positions(seeded, xlsx):
    with session_scope(seeded) as s:
        apply_positions(s, parse_b3_positions(xlsx))
    with session_scope(seeded) as s:
        h = {x.asset.code: x for x in s.query(InvHolding)}
        assert h["ACAO_B"].quantity == Decimal("25")
        assert h["FII_B"].quantity == Decimal("0")
        assert h["ACAO_C"].goal_id is None  # fora da política, mas a posição fica registrada
        assert h["ACAO_C"].asset.class_code == "ACOES_BR" and h["ACAO_C"].asset.price_source == "brapi"
        cdb = h["CDB_FICTICIO_CDI"]
        assert cdb.asset.class_code == "RF" and cdb.asset.is_generic
        assert cdb.manual_value == Decimal("2104.6")
        assert h["ETF_EUA"].quantity == Decimal("0.4")  # não é da B3, intocado
        assert cdb.account.kind == "b3"
        # aplicar de novo não muda nada
        d = diff_positions(s, parse_b3_positions(xlsx))
        assert not (d.changed or d.zeroed or d.outside or d.new)


def test_same_code_in_two_rows_is_summed(seeded):
    rows = [
        B3Position("ACAO_A", "acao", Decimal("30"), Decimal("1080"), "BANCO INTER S.A.", "A"),
        B3Position("ACAO_A", "acao", Decimal("20"), Decimal("720"), "OUTRA CORRETORA", "A"),
    ]
    with session_scope(seeded) as s:
        d = diff_positions(s, rows)
    assert "ACAO_A" not in {c.code for c in d.changed}


def test_empty_b3_account_is_created_when_missing(sessions, xlsx):
    with session_scope(sessions) as s:
        apply_positions(s, parse_b3_positions(xlsx))
    with session_scope(sessions) as s:
        assert s.query(InvAccount).filter_by(kind="b3").count() == 1
        assert s.query(InvAsset).count() == 7


def test_imported_rf_added_to_policy_is_still_zeroed_when_it_leaves_b3(seeded, xlsx):
    with session_scope(seeded) as s:
        apply_positions(s, parse_b3_positions(xlsx))
    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    lt = next(g for g in data["objetivos"] if g["codigo"] == "independencia")
    lt["ativos"].append({"codigo": "CDB_FICTICIO_CDI", "classe": "RF", "valor": 0})
    with session_scope(seeded) as s:
        inv_repo.upsert_policy(s, data, with_positions=False)
    rows = [p for p in parse_b3_positions(xlsx) if p.code != "CDB_FICTICIO_CDI"]
    with session_scope(seeded) as s:
        d = diff_positions(s, rows)
    assert "CDB_FICTICIO_CDI" in [z.code for z in d.zeroed]


def test_real_export_with_broken_dimension_tag(xlsx):
    """O export real da B3 vem com <dimension ref="A1"/>: em read_only o openpyxl só leria A1."""
    import re
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(xlsx))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                data = re.sub(rb'<dimension ref="[^"]*"\s*/>', b'<dimension ref="A1"/>', data)
            out.writestr(item, data)
    pos = by_code(parse_b3_positions(buf.getvalue()))
    assert pos["ACAO_B"].quantity == Decimal("25")
    assert len(pos) == 7


def test_custom_account_for_b3_asset_is_not_duplicated_by_import(sessions, xlsx):
    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    lt = next(g for g in data["objetivos"] if g["codigo"] == "independencia")
    for a in lt["ativos"]:
        if a["codigo"] == "BOVA11":
            a["conta"] = "Inter - titular 2"
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, data, with_positions=True)
    with session_scope(sessions) as s:
        assert s.query(InvAccount).filter_by(name="Inter - titular 2").one().kind == "b3"
        apply_positions(s, parse_b3_positions(xlsx))
    with session_scope(sessions) as s:
        rows = s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "BOVA11").all()
        assert len(rows) == 1 and rows[0].quantity == Decimal("12")


def _with_loans(xlsx: bytes, rows) -> bytes:
    """Acrescenta a aba "Empréstimos" no layout do export real da B3."""
    wb = load_workbook(io.BytesIO(xlsx))
    ws = wb.create_sheet("Empréstimos")
    ws.append(["Produto", "Instituição", "Natureza", "Número de Contrato", "Modalidade", "OPA",
               "Liquidação antecipada", "Taxa", "Comissão", "Data de registro", "Data de vencimento",
               "Quantidade", "Preço de Fechamento", "Valor Atualizado"])
    for produto, natureza, qtd, preco in rows:
        ws.append([produto, "INTER DTVM", natureza, "000000001", "Registro", "SIM", "SIM", 0.1, "-",
                   "09/10/2026", "03/11/2026", qtd, preco, qtd * preco])
    ws.append([""])
    ws.append([""] * 13 + ["Total"])
    return _workbook_bytes(wb)


def test_lent_shares_still_count_as_position(seeded, xlsx):
    """Ação emprestada (Doador) continua sendo nossa: soma na posição e não é zerada."""
    content = _with_loans(xlsx, [
        ("FII_B - FUNDO FICTICIO B", "Doador", 4, 160.0),          # emprestado inteiro: só aparece aqui
        ("BOVA11 - ISHARES BOVA CI", "Doador", 3, 130.0),          # parte emprestada: soma com a aba ETF
        ("ACAO_A - EMPRESA FICTICIA A S.A.", "Tomador", 99, 36.0),  # tomado emprestado: não é nosso
    ])
    qty: dict[str, Decimal] = {}
    for p in parse_b3_positions(content):  # uma linha por aba; o diff soma por código
        qty[p.code] = qty.get(p.code, Decimal(0)) + p.quantity
    assert qty["FII_B"] == Decimal("4")
    assert qty["BOVA11"] == Decimal("15")
    assert qty["ACAO_A"] == Decimal("50")
    with session_scope(seeded) as s:
        d = diff_positions(s, parse_b3_positions(content))
    assert "FII_B" not in [z.code for z in d.zeroed]
