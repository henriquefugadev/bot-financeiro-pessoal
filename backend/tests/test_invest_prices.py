"""Cotações com cache (tarefa 4 da I1). Sem rede: tudo via httpx.MockTransport."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.db import session_scope
from app.invest import prices
from app.invest.prices import (
    BcbProvider,
    BrapiProvider,
    MercadoBitcoinProvider,
    Quote,
    YahooProvider,
    latest_prices,
    latest_series,
    refresh_prices,
)
from app.models import InvAsset, InvMarketSeries, InvPrice

NOW = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def brapi_ok(symbol: str, price: float) -> httpx.Response:
    return httpx.Response(
        200,
        json={"results": [{"symbol": symbol, "currency": "BRL", "regularMarketPrice": price,
                           "regularMarketTime": "2026-10-23T12:40:30.000Z"}]},
    )


# --------------------------------------------------------------- providers
def test_brapi_fetches_one_ticker_per_request_with_token():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.path, req.url.params.get("token")))
        return brapi_ok(req.url.path.rsplit("/", 1)[-1], 130.5)

    quotes = BrapiProvider("tok", client(handler)).fetch(["BOVA11", "ITUB4"])
    assert seen == [("/api/quote/BOVA11", "tok"), ("/api/quote/ITUB4", "tok")]
    assert quotes["BOVA11"] == Quote(Decimal("130.5"), "BRL", date(2026, 10, 23))


def test_brapi_skips_unknown_ticker_and_keeps_going():
    def handler(req):
        if req.url.path.endswith("XPTO3"):
            return httpx.Response(404, json={"error": True, "message": "Não encontramos a ação XPTO3"})
        return brapi_ok("ITUB4", 40)

    quotes = BrapiProvider("tok", client(handler)).fetch(["XPTO3", "ITUB4"])
    assert list(quotes) == ["ITUB4"]


def test_brapi_stops_on_429():
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(429, json={"message": "Too Many Requests"})

    assert BrapiProvider("tok", client(handler)).fetch(["A", "B", "C"]) == {}
    assert len(calls) == 1  # respeita o limite: não insiste nos outros


def test_timeout_skips_only_that_ticker():
    def handler(req):
        if req.url.path.endswith("LENTO3"):
            raise httpx.ReadTimeout("timeout", request=req)
        return brapi_ok("ITUB4", 40)

    assert list(BrapiProvider("tok", client(handler)).fetch(["LENTO3", "ITUB4"])) == ["ITUB4"]


def test_provider_respects_deadline():
    clock = iter([0.0, 9.0, 9.0])  # lido uma vez antes de cada requisição
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return brapi_ok("X", 1)

    p = BrapiProvider("tok", client(handler), clock=lambda: next(clock))
    quotes = p.fetch(["A", "B", "C"], deadline=8.0)
    assert len(calls) == 1 and len(quotes) == 1


def test_yahoo():
    def handler(req):
        if req.url.path.endswith("NADA"):
            return httpx.Response(404, json={"chart": {"result": None, "error": {"code": "Not Found"}}})
        ts = int(datetime(2026, 10, 22, 20, tzinfo=timezone.utc).timestamp())
        return httpx.Response(200, json={"chart": {"result": [{"meta": {
            "currency": "USD", "regularMarketPrice": 702.3, "regularMarketTime": ts}}], "error": None}})

    quotes = YahooProvider(client(handler)).fetch(["VOO", "NADA"])
    assert quotes == {"VOO": Quote(Decimal("702.3"), "USD", date(2026, 10, 22))}


def test_mercado_bitcoin_batch():
    def handler(req):
        assert req.url.params["symbols"] == "BTC-BRL"
        ts = int(NOW.timestamp())
        return httpx.Response(200, json=[{"pair": "BTC-BRL", "last": "412879.00000000", "date": ts}])

    quotes = MercadoBitcoinProvider(client(handler)).fetch(["BTC"])
    assert quotes == {"BTC": Quote(Decimal("412879.00000000"), "BRL", date(2026, 10, 23))}


def test_bcb_ptax_takes_last_quote():
    def handler(req):
        assert "CotacaoDolarPeriodo" in str(req.url)
        return httpx.Response(200, json={"value": [
            {"cotacaoCompra": 5.05, "cotacaoVenda": 5.0564, "dataHoraCotacao": "2026-10-21 13:08:17.041224"},
            {"cotacaoCompra": 5.03, "cotacaoVenda": 5.0383, "dataHoraCotacao": "2026-10-22 13:12:09.300403"},
        ]})

    assert BcbProvider(client(handler), today=lambda: date(2026, 10, 23)).fetch_usd_brl() == (
        date(2026, 10, 22), Decimal("5.0383"))


def test_bcb_failure_returns_none():
    def handler(req):
        raise httpx.ConnectTimeout("x", request=req)

    assert BcbProvider(client(handler)).fetch_usd_brl() is None


# --------------------------------------------------------------- cache
class FakeProvider:
    def __init__(self, quotes):
        self.quotes, self.asked = quotes, []

    def fetch(self, codes, deadline=None):
        self.asked.append(list(codes))
        return {c: self.quotes[c] for c in codes if c in self.quotes}


class FakeBcb:
    def __init__(self, value=(date(2026, 10, 22), Decimal("5.0383"))):
        self.value, self.calls = value, 0

    def fetch_usd_brl(self):
        self.calls += 1
        return self.value


def _assets(s):
    s.add_all([
        InvAsset(code="BOVA11", class_code="ACOES_BR", market="B3", price_source="brapi", fractional=False),
        InvAsset(code="VOO", class_code="EXTERIOR", market="US", currency="USD", price_source="yahoo"),
        InvAsset(code="RF_X", class_code="RF", is_generic=True),
    ])


def test_refresh_saves_prices_and_dollar(sessions):
    with session_scope(sessions) as s:
        _assets(s)
    brapi = FakeProvider({"BOVA11": Quote(Decimal("130.5"), "BRL", date(2026, 10, 23))})
    yahoo = FakeProvider({"VOO": Quote(Decimal("702.3"), "USD", date(2026, 10, 22))})
    with session_scope(sessions) as s:
        report = refresh_prices(s, {"brapi": brapi, "yahoo": yahoo}, FakeBcb(), now=lambda: NOW)
    assert report.updated == 2 and report.series_updated == ["USDBRL"]
    assert brapi.asked == [["BOVA11"]]  # genérico não é cotado

    with session_scope(sessions) as s:
        latest = latest_prices(s)
        assert latest["BOVA11"].price == Decimal("130.5")
        assert latest["VOO"].currency == "USD"
        assert latest["VOO"].price_date == date(2026, 10, 22)
        assert latest_series(s, "USDBRL") == (date(2026, 10, 22), Decimal("5.0383"))


def test_refresh_skips_fresh_prices(sessions):
    with session_scope(sessions) as s:
        _assets(s)
    brapi = FakeProvider({"BOVA11": Quote(Decimal("130.5"), "BRL", date(2026, 10, 23))})
    bcb = FakeBcb()
    with session_scope(sessions) as s:
        refresh_prices(s, {"brapi": brapi}, bcb, now=lambda: NOW)
    with session_scope(sessions) as s:
        report = refresh_prices(s, {"brapi": brapi}, bcb, now=lambda: NOW + timedelta(hours=19))
    assert brapi.asked == [["BOVA11"]] and bcb.calls == 1
    assert report.fresh >= 1
    with session_scope(sessions) as s:
        refresh_prices(s, {"brapi": brapi}, bcb, now=lambda: NOW + timedelta(hours=21))
    assert len(brapi.asked) == 2 and bcb.calls == 2


def test_refresh_same_day_updates_row(sessions):
    with session_scope(sessions) as s:
        _assets(s)
    with session_scope(sessions) as s:
        refresh_prices(s, {"brapi": FakeProvider({"BOVA11": Quote(Decimal("130"), "BRL", date(2026, 10, 23))})},
                       None, now=lambda: NOW)
    with session_scope(sessions) as s:
        refresh_prices(s, {"brapi": FakeProvider({"BOVA11": Quote(Decimal("131"), "BRL", date(2026, 10, 23))})},
                       None, now=lambda: NOW + timedelta(days=1))
    with session_scope(sessions) as s:
        assert s.query(InvPrice).count() == 1
        assert latest_prices(s)["BOVA11"].price == Decimal("131")


def test_refresh_missing_provider_and_failures_are_reported(sessions):
    with session_scope(sessions) as s:
        _assets(s)
    with session_scope(sessions) as s:
        report = refresh_prices(s, {"brapi": FakeProvider({})}, FakeBcb(None), now=lambda: NOW)
    assert sorted(report.failed) == ["BOVA11", "VOO"]
    assert report.series_updated == []
    with session_scope(sessions) as s:
        assert s.query(InvMarketSeries).count() == 0


def test_refresh_stops_when_budget_is_over(sessions):
    with session_scope(sessions) as s:
        _assets(s)
    clock = iter([0.0, 100.0, 100.0, 100.0, 100.0])
    brapi = FakeProvider({"BOVA11": Quote(Decimal("1"), "BRL", date(2026, 10, 23))})
    with session_scope(sessions) as s:
        report = refresh_prices(s, {"brapi": brapi}, FakeBcb(), budget_s=8, now=lambda: NOW, clock=lambda: next(clock))
    assert report.out_of_time is True
    assert brapi.asked == []


def test_quote_currency_must_match_asset(sessions, caplog):
    with session_scope(sessions) as s:
        _assets(s)
    yahoo = FakeProvider({"VOO": Quote(Decimal("3500"), "BRL", date(2026, 10, 22))})
    with session_scope(sessions) as s:
        report = refresh_prices(s, {"yahoo": yahoo}, None, now=lambda: NOW)
    assert "VOO" in report.failed


@pytest.mark.parametrize("module_attr", ["STALE_AFTER"])
def test_stale_threshold_is_20h(module_attr):
    assert getattr(prices, module_attr) == timedelta(hours=20)


@pytest.mark.parametrize("provider_cls", ["brapi", "yahoo", "mb"])
def test_request_timeout_is_capped_by_deadline(provider_cls):
    """Requisição que começa perto do prazo não pode durar os 5 s inteiros."""
    seen = []

    def handler(req):
        seen.append(req.extensions["timeout"]["read"])
        return httpx.Response(500)

    c, clock = client(handler), (lambda: 7.0)
    p = {"brapi": lambda: BrapiProvider("t", c, clock=clock), "yahoo": lambda: YahooProvider(c, clock=clock),
         "mb": lambda: MercadoBitcoinProvider(c, clock=clock)}[provider_cls]()
    p.fetch(["X"], deadline=8.0)
    assert seen and seen[0] == pytest.approx(1.0)
