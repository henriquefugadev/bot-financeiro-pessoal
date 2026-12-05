"""Gera tests/fixtures/b3_posicao.xlsx: planilha de "Posição" da Área do Investidor da B3
com dados INVENTADOS (nada de conta, CPF ou posição real).

Layout: abas e colunas do export da B3 (Extratos -> Posição -> baixar Excel). Quando
chegar uma planilha real, confira as abas/colunas com ela e ajuste aqui.

    python backend/tests/fixtures/make_b3_fixture.py
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).with_name("b3_posicao.xlsx")
INST = "BANCO INTER S.A."

SHEETS = {
    "Acoes": (
        ["Produto", "Instituição", "Conta", "Código de Negociação", "CNPJ da Empresa", "Código ISIN / Distribuição",
         "Tipo", "Escriturador", "Quantidade", "Quantidade Disponível", "Quantidade Indisponível", "Motivo",
         "Preço de Fechamento", "Valor Atualizado"],
        [
            ["ACAO_A - EMPRESA FICTICIA A S.A.", INST, "000001", "ACAO_A", "00.000.000/0001-00", "BRACAOACNOR0",
             "ON", "BANCO FICTICIO", 50, 50, 0, "-", 36.0, 1800.0],
            ["ACAO_B - EMPRESA FICTICIA B S.A.", INST, "000001", "ACAO_B", "00.000.000/0002-00", "BRACAOBACNPR0",
             "PN", "BANCO FICTICIO", 25, 25, 0, "-", 52.0, 1300.0],
            ["ACAO_C - EMPRESA FORA DA POLITICA", INST, "000001", "ACAO_C", "00.000.000/0003-00", "BRACAOCACNOR0",
             "ON", "BANCO FICTICIO", 7, 7, 0, "-", 10.0, 70.0],
        ],
    ),
    "BDR": (
        ["Produto", "Instituição", "Conta", "Código de Negociação", "Código ISIN / Distribuição", "Tipo",
         "Quantidade", "Quantidade Disponível", "Quantidade Indisponível", "Motivo", "Preço de Fechamento",
         "Valor Atualizado"],
        [],
    ),
    "ETF": (
        ["Produto", "Instituição", "Conta", "Código de Negociação", "CNPJ do Fundo", "Código ISIN / Distribuição",
         "Tipo", "Quantidade", "Quantidade Disponível", "Quantidade Indisponível", "Motivo", "Preço de Fechamento",
         "Valor Atualizado"],
        [
            ["BOVA11 - ISHARES BOVA CI", INST, "000001", "BOVA11", "00.000.000/0004-00", "BRBOVACTF003", "Cotas",
             12, 12, 0, "-", 130.0, 1560.0],
        ],
    ),
    "Fundo de Investimento": (
        ["Produto", "Instituição", "Conta", "Código de Negociação", "CNPJ do Fundo", "Código ISIN / Distribuição",
         "Tipo", "Administrador", "Quantidade", "Quantidade Disponível", "Quantidade Indisponível", "Motivo",
         "Preço de Fechamento", "Valor Atualizado"],
        [
            ["FII_A - FUNDO IMOBILIARIO FICTICIO", INST, "000001", "FII_A", "00.000.000/0005-00", "BRFIIACTF000",
             "Cotas", "ADM FICTICIA", 150, 150, 0, "-", 9.8, 1470.0],
        ],
    ),
    "Renda Fixa": (
        ["Produto", "Instituição", "Emissor", "Código", "Indexador", "Tipo de regime", "Data de Emissão",
         "Vencimento", "Quantidade", "Quantidade Disponível", "Quantidade Indisponível", "Motivo", "Contraparte",
         "Preço Atualizado MTM", "Valor Atualizado MTM", "Preço Atualizado CURVA", "Valor Atualizado CURVA"],
        [
            ["CDB - BANCO FICTICIO S.A.", INST, "BANCO FICTICIO S.A.", "CDB000000001", "DI", "-", "01/03/2026",
             "01/03/2028", 2, 2, 0, "-", "-", "-", "-", 1052.3, 2104.6],
        ],
    ),
    "Tesouro Direto": (
        ["Produto", "Instituição", "Código ISIN", "Indexador", "Vencimento", "Quantidade", "Quantidade Disponível",
         "Quantidade Indisponível", "Motivo", "Valor Aplicado", "Valor bruto", "Valor líquido", "Valor Atualizado"],
        [
            ["Tesouro IPCA+ 2035", INST, "BRSTNCNTB000", "IPCA", "15/05/2035", 0.31, 0.31, 0, "-", 480.0, 512.4,
             505.1, 512.4],
        ],
    ),
}


def build(path: Path = OUT) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    for name, (header, rows) in SHEETS.items():
        ws = wb.create_sheet(name)
        ws.append(header)
        for row in rows:
            ws.append(row)
        # a B3 fecha cada aba com uma linha de total (sem produto)
        value_col = len(header) - 1
        total = [""] * len(header)
        total[value_col - 1] = "Total"
        total[value_col] = sum(r[value_col] for r in rows if isinstance(r[value_col], (int, float)))
        ws.append([])
        ws.append(total)
    wb.save(path)
    return path


if __name__ == "__main__":
    print(build())
