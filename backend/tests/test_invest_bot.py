"""Fluxos de investimento no bot (planilha da B3, comandos, "fiz assim") com Telegram falso."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
import yaml

from app.bot import BotService
from app.config import get_settings
from app.db import session_scope
from app.invest import repository as inv_repo
from app.invest.b3_import import XLSX_MIME
from app.models import InvAsset, InvHolding, InvImport

from .conftest import FIXTURES, ROOT
from .test_bot import CHAT, FakeExtractor, FakeStorage, FakeTelegram, callback_update, link_chat, text_update

NOW = datetime(2026, 10, 23, 12, tzinfo=timezone.utc)
_seq = iter(range(50_000, 60_000))


class XlsxTelegram(FakeTelegram):
    def __init__(self, content: bytes):
        super().__init__()
        self.content = content

    def download_file(self, file_id):
        return self.content


def doc_update(file_name="posicao-2026-10-23.xlsx", mime=XLSX_MIME, chat_id=CHAT):
    return {
        "update_id": next(_seq),
        "message": {"message_id": 9, "chat": {"id": chat_id},
                    "document": {"file_id": "f1", "mime_type": mime, "file_name": file_name}},
    }


@pytest.fixture
def seeded(sessions):
    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, data, with_positions=True)
    return sessions


@pytest.fixture
def make_bot(seeded, clean_db, system_sessions, household_a):
    link_chat(system_sessions, household_a)  # chat 111 = casa A

    def factory(content: bytes = b""):
        tg = XlsxTelegram(content)
        bot = BotService(
            settings=get_settings(), telegram=tg, extractor=FakeExtractor(), storage=FakeStorage(),
            session_factory=clean_db, now=lambda: NOW,
        )
        return bot, tg

    return factory


@pytest.fixture
def xlsx() -> bytes:
    return (FIXTURES / "b3_posicao.xlsx").read_bytes()


def buttons(tg) -> list[str]:
    markup = tg.edits[-1]["markup"] if tg.edits and tg.edits[-1]["markup"] else tg.sent[-1]["markup"]
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


# ------------------------------------------------------------ planilha B3
def test_spreadsheet_shows_diff_and_applies_on_confirm(make_bot, seeded, xlsx):
    bot, tg = make_bot(xlsx)
    bot.handle_update(doc_update())
    text = tg.last_text
    assert "ACAO_B: 23 → 25" in text
    assert "FII_B" in text and "Fora da política" in text and "ACAO_C" in text
    ok, cancel = buttons(tg)
    assert ok.startswith("iv:imp:") and ok.endswith(":ok") and cancel.endswith(":no")
    assert all(len(b.encode()) <= 64 for b in (ok, cancel))
    with session_scope(seeded) as s:  # nada gravado antes de confirmar
        assert s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "ACAO_B").one().quantity == Decimal("23")

    bot.handle_update(callback_update(ok))
    assert "Posição atualizada" in tg.last_text
    with session_scope(seeded) as s:
        assert s.query(InvHolding).join(InvAsset).filter(InvAsset.code == "ACAO_B").one().quantity == Decimal("25")
        assert s.query(InvImport).one().status == "applied"

    bot.handle_update(callback_update(ok))  # clicar de novo não faz nada
    assert tg.answers[-1][1] == "Essa planilha já foi resolvida."


def test_spreadsheet_cancel(make_bot, seeded, xlsx):
    bot, tg = make_bot(xlsx)
    bot.handle_update(doc_update())
    _, cancel = buttons(tg)
    bot.handle_update(callback_update(cancel))
    assert "cancelad" in tg.last_text.lower()
    with session_scope(seeded) as s:
        assert s.query(InvImport).one().status == "cancelled"
        assert s.query(InvAsset).filter_by(code="ACAO_C").count() == 0


def test_spreadsheet_detected_by_file_name(make_bot, xlsx):
    bot, tg = make_bot(xlsx)
    bot.handle_update(doc_update(mime="application/octet-stream"))
    assert "Planilha da B3" in tg.last_text


def test_bad_spreadsheet_shows_error(make_bot):
    bot, tg = make_bot(b"lixo")
    bot.handle_update(doc_update())
    assert "Não consegui abrir" in tg.last_text


def test_spreadsheet_without_changes(make_bot, xlsx):
    bot, tg = make_bot(xlsx)
    bot.handle_update(doc_update())
    bot.handle_update(callback_update(buttons(tg)[0]))
    bot.handle_update(doc_update())
    assert "já bate" in tg.last_text
    assert not tg.edits[-1]["markup"]


def test_import_from_other_chat_is_refused(make_bot, seeded, xlsx):
    bot, tg = make_bot(xlsx)
    bot.handle_update(doc_update())
    ok = buttons(tg)[0]
    with session_scope(seeded) as s:
        s.query(InvImport).one().chat_id = 222
    bot.handle_update(callback_update(ok))
    assert tg.answers[-1][1] == "Essa planilha já foi resolvida."
    with session_scope(seeded) as s:
        assert s.query(InvImport).one().status == "pending"


# ------------------------------------------------------------ comandos
from datetime import date  # noqa: E402

from app.invest.bot import parse_amount  # noqa: E402
from app.models import InvAccount, InvMarketSeries, InvPrice, InvSuggestion, InvTransaction  # noqa: E402

PRICES = {"ACAO_A": ("36", "BRL"), "ACAO_B": ("52", "BRL"), "BOVA11": ("130", "BRL"), "FII_A": ("9.8", "BRL"),
          "FII_B": ("160", "BRL"), "ETF_EUA": ("540", "USD"), "BTC": ("600000", "BRL")}


@pytest.fixture
def priced(seeded):
    with session_scope(seeded) as s:
        assets = {a.code: a for a in s.query(InvAsset)}
        for code, (price, cur) in PRICES.items():
            s.add(InvPrice(asset_id=assets[code].id, price_date=date(2026, 10, 22), close=Decimal(price),
                           currency=cur, source="teste", fetched_at=NOW))
        s.add(InvMarketSeries(series="USDBRL", ref_date=date(2026, 10, 22), value=Decimal("5.40"), fetched_at=NOW))
    return seeded


class NoNetwork:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return {}, None


@pytest.fixture
def cmd_bot(make_bot, priced):
    bot, tg = make_bot()
    bot.invest.price_providers = NoNetwork()
    return bot, tg


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1500", (Decimal("1500"), None)),
        ("1.500", (Decimal("1500"), None)),
        ("1500,50", (Decimal("1500.50"), None)),
        ("1.500,50", (Decimal("1500.50"), None)),
        ("R$ 1.500", (Decimal("1500"), None)),
        ("1500.50", (Decimal("1500.50"), None)),
        ("1500+87,30", (Decimal("1500"), Decimal("87.30"))),
        ("1500 + 87,30 + 12", (Decimal("1500"), Decimal("99.30"))),
        ("0+87,30", (Decimal("0"), Decimal("87.30"))),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "-100", "0", "1500+", "1,500,00", "1e5"])
def test_parse_amount_invalid(text):
    assert parse_amount(text) is None


def test_aporte_suggests_and_saves(cmd_bot, priced):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/aporte 1500"))
    text = tg.last_text
    assert "Aporte de R$ 1.500,00" in text
    assert "Reserva de emergência — R$ 1.050,00" in text
    assert "Cotações de 22/10/2026" in text
    ok, no = buttons(tg)
    assert ok.startswith("iv:sug:") and ok.endswith(":ok") and no.endswith(":no")
    assert len(ok.encode()) <= 64
    assert bot.invest.price_providers.calls == 1  # tentou atualizar o que estivesse velho
    with session_scope(priced) as s:
        sug = s.query(InvSuggestion).one()
        assert sug.status == "sugerido" and sug.chat_id == CHAT and sug.amount == Decimal("1500")
        assert sug.policy_snapshot["objetivos"][0]["codigo"] == "reserva"
        assert sum(Decimal(o["amount"]) for o in sug.result["orders"]) + Decimal(sug.result["leftover"]) == Decimal("1500")


@pytest.mark.parametrize("text", ["/aporte", "/aporte abc", "/aporte -5", "/aporte 0"])
def test_aporte_invalid_amount(cmd_bot, priced, text):
    bot, tg = cmd_bot
    bot.handle_update(text_update(text))
    assert "/aporte 1500" in tg.last_text
    with session_scope(priced) as s:
        assert s.query(InvSuggestion).count() == 0


def test_aporte_with_manual_proventos(cmd_bot, priced):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/aporte 1500+87,30"))
    assert "R$ 1.500,00 novos + R$ 87,30 de proventos" in tg.last_text
    with session_scope(priced) as s:
        assert s.query(InvSuggestion).one().amount == Decimal("1587.30")


def test_aporte_sums_unreinvested_proventos(cmd_bot, priced):
    with session_scope(priced) as s:
        acc = s.query(InvAccount).filter_by(kind="b3").first()
        fii = s.query(InvAsset).filter_by(code="FII_A").one()
        s.add(InvTransaction(account_id=acc.id, asset_id=fii.id, type="provento", amount=Decimal("12.50"),
                             source="b3", external_ref="prov-1"))
    bot, tg = cmd_bot
    bot.handle_update(text_update("/aporte 1500"))
    assert "R$ 12,50 de proventos" in tg.last_text
    with session_scope(priced) as s:
        sug = s.query(InvSuggestion).one()
        assert sug.amount == Decimal("1512.50")
        assert len(sug.result["provento_ids"]) == 1


def test_aporte_without_price_asks_for_pos(make_bot, seeded):
    bot, tg = make_bot()
    bot.invest.price_providers = NoNetwork()
    bot.handle_update(text_update("/aporte 1500"))
    assert "/pos" in tg.last_text
    with session_scope(seeded) as s:
        assert s.query(InvSuggestion).count() == 0


def test_aporte_survives_price_refresh_crash(cmd_bot, priced):
    bot, tg = cmd_bot

    def boom():
        raise RuntimeError("rede")

    bot.invest.price_providers = boom
    bot.handle_update(text_update("/aporte 1500"))
    assert "Aporte de R$ 1.500,00" in tg.last_text


def test_carteira_and_metas(cmd_bot):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/carteira"))
    assert "Carteira" in tg.last_text and "Independência financeira" in tg.last_text
    bot.handle_update(text_update("/metas"))
    assert "Metas" in tg.last_text and "Viagens" in tg.last_text


def test_invest_command_uses_chat_household(cmd_bot, sessions_b):
    """/carteira no chat da casa A não enxerga a posição gravada na casa B."""
    bot, tg = cmd_bot
    bot.handle_update(text_update("/carteira"))
    before = tg.sent[-1]["text"]
    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    with session_scope(sessions_b) as s:
        inv_repo.upsert_policy(s, data, with_positions=True)
        for h in s.query(InvHolding).join(InvAsset).filter(InvAsset.code.in_(["BTC", "ACAO_A"])):
            h.quantity, h.manual_value = Decimal("1000"), None
    bot.handle_update(text_update("/carteira"))
    assert tg.sent[-1]["text"] == before


def test_carteira_lists_outside_policy(cmd_bot, priced, xlsx):
    bot, tg = cmd_bot
    tg.content = xlsx
    bot.handle_update(doc_update())
    bot.handle_update(callback_update(buttons(tg)[0]))
    bot.handle_update(text_update("/carteira"))
    text = tg.sent[-1]["text"]  # last_text pegaria a edição da planilha
    assert "Fora da política" in text and "CDB_FICTICIO_CDI: R$ 2.104,60" in text
    assert "ACAO_C: sem cotação" in text


def holding(sessions, code):
    with session_scope(sessions) as s:
        h = s.query(InvHolding).join(InvAsset).filter(InvAsset.code == code).one()
        return h.quantity, h.manual_value


def test_pos_quantity(cmd_bot, priced):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/pos etf_eua 0,75"))
    assert "ETF_EUA" in tg.last_text and "0,75" in tg.last_text
    assert holding(priced, "ETF_EUA") == (Decimal("0.75"), None)


def test_pos_value_in_reais(cmd_bot, priced):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/pos TESOURO_SELIC R$ 2.000,50"))
    assert holding(priced, "TESOURO_SELIC") == (None, Decimal("2000.50"))
    assert "R$ 2.000,50" in tg.last_text


def test_pos_value_of_dollar_asset_is_converted(cmd_bot, priced):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/pos ETF_EUA R$540"))
    assert holding(priced, "ETF_EUA") == (None, Decimal("100.00"))  # 540 / 5,40


@pytest.mark.parametrize(
    "text,expected",
    [
        ("/pos", "Use assim"),
        ("/pos BOVA11", "Use assim"),
        ("/pos BOVA11 abc", "Use assim"),
        ("/pos BOVA11 -3", "Use assim"),
        ("/pos NAOEXISTE 10", "cadastre"),
        ("/pos TESOURO_SELIC 3", "R$VALOR"),
    ],
)
def test_pos_errors(cmd_bot, priced, text, expected):
    bot, tg = cmd_bot
    before = holding(priced, "BOVA11")
    bot.handle_update(text_update(text))
    assert expected in tg.last_text
    assert holding(priced, "BOVA11") == before


def test_help_lists_invest_commands(cmd_bot):
    bot, tg = cmd_bot
    bot.handle_update(text_update("/ajuda"))
    for cmd in ("/aporte", "/carteira", "/metas", "/pos"):
        assert cmd in tg.last_text


# ------------------------------------------------------------ "fiz assim"
from datetime import timedelta  # noqa: E402


def suggestion_buttons(tg):
    markup = tg.sent[-1]["markup"]
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def big_aporte(bot, tg, value="20000"):
    """Aporte grande: completa a reserva e chega no longo prazo (ações inteiras, RF, BTC...)."""
    bot.handle_update(text_update(f"/aporte {value}"))
    return suggestion_buttons(tg)


def test_fiz_assim_adds_orders_to_holdings(cmd_bot, priced):
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    with session_scope(priced) as s:
        sug = s.query(InvSuggestion).one()
        orders = sug.result["orders"]
        before = {h.asset.code: (h.quantity, h.manual_value) for h in s.query(InvHolding)}
    bot.handle_update(callback_update(ok))
    assert tg.answers[-1][1] == "Registrado!"
    assert "Registrei" in tg.sent[-1]["text"]
    assert tg.markup_cleared  # botões somem da mensagem da sugestão

    with session_scope(priced) as s:
        assert s.query(InvSuggestion).one().status == "executado"
        after = {h.asset.code: (h.quantity, h.manual_value) for h in s.query(InvHolding)}
        txs = s.query(InvTransaction).filter_by(source="sugestao").all()
        assert len(txs) == len(orders)
        assert {t.external_ref for t in txs} == {f"{sug.id}:{o['asset_code']}" for o in orders}
        assert all(t.type == "compra" and t.suggestion_id == sug.id for t in txs)
    for o in orders:
        code = o["asset_code"]
        old_q, old_v = before[code]
        new_q, new_v = after[code]
        if old_q is not None and o["quantity"] is not None:
            assert new_q == old_q + Decimal(o["quantity"])
        else:
            assert new_v == (old_v or 0) + Decimal(o["amount"])


def test_fiz_assim_twice_does_nothing(cmd_bot, priced):
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    bot.handle_update(callback_update(ok))
    with session_scope(priced) as s:
        snapshot = {h.asset.code: (h.quantity, h.manual_value) for h in s.query(InvHolding)}
        n = s.query(InvTransaction).count()
    bot.handle_update(callback_update(ok))
    assert tg.answers[-1][1] == "Essa sugestão já foi resolvida."
    with session_scope(priced) as s:
        assert {h.asset.code: (h.quantity, h.manual_value) for h in s.query(InvHolding)} == snapshot
        assert s.query(InvTransaction).count() == n


def test_fiz_assim_from_other_chat_is_refused(cmd_bot, priced):
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    with session_scope(priced) as s:
        s.query(InvSuggestion).one().chat_id = 222
    bot.handle_update(callback_update(ok))
    assert tg.answers[-1][1] == "Essa sugestão já foi resolvida."
    with session_scope(priced) as s:
        assert s.query(InvSuggestion).one().status == "sugerido"
        assert s.query(InvTransaction).count() == 0


def test_older_suggestion_cannot_be_executed(cmd_bot, priced):
    bot, tg = cmd_bot
    first_ok, _ = big_aporte(bot, tg)
    bot.now = bot.invest.now = lambda: NOW + timedelta(minutes=5)
    big_aporte(bot, tg, "1500")
    bot.handle_update(callback_update(first_ok))
    assert "mais nova" in tg.answers[-1][1]
    with session_scope(priced) as s:
        assert s.query(InvTransaction).count() == 0


def test_expired_suggestion_cannot_be_executed(cmd_bot, priced):
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    bot.invest.now = lambda: NOW + timedelta(days=8)
    bot.handle_update(callback_update(ok))
    assert "antiga" in tg.answers[-1][1]
    with session_scope(priced) as s:
        assert s.query(InvSuggestion).one().status == "sugerido"


def test_discard(cmd_bot, priced):
    bot, tg = cmd_bot
    _, no = big_aporte(bot, tg)
    bot.handle_update(callback_update(no))
    assert tg.answers[-1][1] == "Descartada"
    with session_scope(priced) as s:
        assert s.query(InvSuggestion).one().status == "descartado"
        assert s.query(InvTransaction).count() == 0
    bot.handle_update(callback_update(no))
    assert tg.answers[-1][1] == "Essa sugestão já foi resolvida."


def test_fiz_assim_marks_proventos_as_reinvested(cmd_bot, priced):
    with session_scope(priced) as s:
        acc = s.query(InvAccount).filter_by(kind="b3").first()
        fii = s.query(InvAsset).filter_by(code="FII_A").one()
        s.add(InvTransaction(account_id=acc.id, asset_id=fii.id, type="provento", amount=Decimal("12.50"),
                             source="b3", external_ref="prov-1"))
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg, "1500")
    bot.handle_update(callback_update(ok))
    with session_scope(priced) as s:
        prov = s.query(InvTransaction).filter_by(external_ref="prov-1").one()
        assert prov.suggestion_id == s.query(InvSuggestion).one().id
    # o próximo /aporte não soma de novo o mesmo provento
    big_aporte(bot, tg, "1500")
    assert "de proventos" not in tg.sent[-1]["text"]


def test_fiz_assim_refused_after_b3_import(cmd_bot, priced, xlsx):
    """A planilha já traz a compra; somar de novo contaria em dobro."""
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    bot.invest.now = lambda: NOW + timedelta(days=2)
    tg.content = xlsx
    bot.handle_update(doc_update())
    bot.handle_update(callback_update(buttons(tg)[0]))
    bot.handle_update(callback_update(ok))
    assert "planilha da B3" in tg.answers[-1][1]
    with session_scope(priced) as s:
        assert s.query(InvTransaction).filter_by(source="sugestao").count() == 0


def test_newer_suggestion_from_other_chat_blocks_older(cmd_bot, priced):
    """A carteira é do casal: a sugestão mais nova vale pros dois chats."""
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    with session_scope(priced) as s:
        s.add(InvSuggestion(reference_date=date(2026, 10, 23), amount=Decimal("100"), policy_snapshot={},
                            result={"orders": []}, chat_id=222, created_at=NOW + timedelta(minutes=1)))
    bot.handle_update(callback_update(ok))
    assert "mais nova" in tg.answers[-1][1]


def test_discarded_newer_suggestion_does_not_block(cmd_bot, priced):
    bot, tg = cmd_bot
    ok, _ = big_aporte(bot, tg)
    bot.invest.now = lambda: NOW + timedelta(minutes=5)
    _, no = big_aporte(bot, tg, "1500")
    bot.handle_update(callback_update(no))
    bot.handle_update(callback_update(ok))
    assert tg.answers[-1][1] == "Registrado!"
