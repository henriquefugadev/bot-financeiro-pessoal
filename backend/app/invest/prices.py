"""Cotações com cache no banco (inv_prices / inv_market_series).

Fontes (escolhidas no spike da I1, ver seção 7 do design):
  - brapi.dev ........ B3 (ações, FIIs, ETFs). 1 ticker por requisição, com token.
  - Yahoo chart ...... ações/ETFs americanos (sem chave, não oficial).
  - Mercado Bitcoin .. cripto em BRL (sem chave).
  - BCB Olinda ....... PTAX do dólar (USDBRL). CDI/IPCA ficam pra I2.

Tudo cabe no limite de tempo da função do Vercel: `refresh_prices` só busca o
que está velho (> 20h) e para quando o orçamento de tempo acaba. Falha numa
fonte nunca derruba a outra; quem chama usa a última cotação do cache.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional, Protocol, Sequence
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import InvAsset, InvMarketSeries, InvPrice

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=20)
MARKET_TZ = ZoneInfo("America/Sao_Paulo")
HTTP_TIMEOUT = 5.0
USER_AGENT = "Mozilla/5.0 (finance-bot)"

Clock = Callable[[], float]


@dataclass(frozen=True)
class Quote:
    price: Decimal
    currency: str
    as_of: date


class PriceProvider(Protocol):
    def fetch(self, codes: Sequence[str], deadline: Optional[float] = None) -> dict[str, Quote]: ...


def _client() -> httpx.Client:
    return httpx.Client(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def _local_date(moment: datetime) -> date:
    return moment.astimezone(MARKET_TZ).date()


def _from_epoch(ts: float) -> date:
    return _local_date(datetime.fromtimestamp(ts, tz=timezone.utc))


def _timeout(clock: Clock, deadline: Optional[float]) -> float:
    """Timeout da requisição: nunca passa do prazo que sobrou (mínimo 0,1 s)."""
    if deadline is None:
        return HTTP_TIMEOUT
    return max(0.1, min(HTTP_TIMEOUT, deadline - clock()))


def _price(value) -> Decimal:
    price = Decimal(str(value))
    if price <= 0:
        raise InvalidOperation(f"preço não positivo: {value}")
    return price


class _PerCodeProvider:
    """Uma requisição por código, em sequência. 429 interrompe a fonte inteira."""

    name = "?"

    def __init__(self, client: Optional[httpx.Client] = None, clock: Clock = time.monotonic) -> None:
        self.client = client or _client()
        self.clock = clock

    def _request(self, code: str, timeout: float) -> httpx.Response:  # pragma: no cover - sobrescrito
        raise NotImplementedError

    def _parse(self, code: str, body) -> Quote:  # pragma: no cover - sobrescrito
        raise NotImplementedError

    def fetch(self, codes: Sequence[str], deadline: Optional[float] = None) -> dict[str, Quote]:
        quotes: dict[str, Quote] = {}
        for code in codes:
            if deadline is not None and self.clock() >= deadline:
                logger.info("%s: sem tempo, parei antes de %s", self.name, code)
                break
            try:
                resp = self._request(code, _timeout(self.clock, deadline))
            except httpx.HTTPError as exc:
                logger.warning("%s %s: falha de rede (%s)", self.name, code, type(exc).__name__)
                continue
            if resp.status_code == 429:
                logger.warning("%s: limite de requisições (429), parando", self.name)
                break
            if resp.status_code != 200:
                logger.warning("%s %s: HTTP %s", self.name, code, resp.status_code)
                continue
            try:
                quotes[code] = self._parse(code, resp.json())
            except (KeyError, IndexError, TypeError, ValueError, InvalidOperation) as exc:
                logger.warning("%s %s: resposta inesperada (%s)", self.name, code, exc)
        return quotes


class BrapiProvider(_PerCodeProvider):
    name = "brapi"

    def __init__(self, token: str, client: Optional[httpx.Client] = None, clock: Clock = time.monotonic) -> None:
        super().__init__(client, clock)
        self.token = token

    def _request(self, code: str, timeout: float) -> httpx.Response:
        params = {"token": self.token} if self.token else {}
        return self.client.get(f"https://brapi.dev/api/quote/{code}", params=params, timeout=timeout)

    def _parse(self, code: str, body) -> Quote:
        q = body["results"][0]
        when = datetime.fromisoformat(str(q["regularMarketTime"]).replace("Z", "+00:00"))
        return Quote(_price(q["regularMarketPrice"]), str(q.get("currency") or "BRL").upper(), _local_date(when))


class YahooProvider(_PerCodeProvider):
    name = "yahoo"

    def _request(self, code: str, timeout: float) -> httpx.Response:
        return self.client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{code}",
            params={"range": "1d", "interval": "1d"},
            timeout=timeout,
        )

    def _parse(self, code: str, body) -> Quote:
        meta = body["chart"]["result"][0]["meta"]
        return Quote(_price(meta["regularMarketPrice"]), str(meta["currency"]).upper(), _from_epoch(meta["regularMarketTime"]))


class MercadoBitcoinProvider:
    """Todos os códigos numa requisição só (BTC -> BTC-BRL)."""

    name = "mercadobitcoin"

    def __init__(self, client: Optional[httpx.Client] = None, clock: Clock = time.monotonic) -> None:
        self.client = client or _client()
        self.clock = clock

    def fetch(self, codes: Sequence[str], deadline: Optional[float] = None) -> dict[str, Quote]:
        if not codes or (deadline is not None and self.clock() >= deadline):
            return {}
        pairs = {f"{c.upper()}-BRL": c for c in codes}
        try:
            resp = self.client.get(
                "https://api.mercadobitcoin.net/api/v4/tickers",
                params={"symbols": ",".join(pairs)},
                timeout=_timeout(self.clock, deadline),
            )
            resp.raise_for_status()
            rows = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("mercadobitcoin: falhou (%s)", type(exc).__name__)
            return {}
        quotes: dict[str, Quote] = {}
        for row in rows:
            code = pairs.get(str(row.get("pair")))
            if code is None:
                continue
            try:
                quotes[code] = Quote(_price(row["last"]), "BRL", _from_epoch(int(row["date"])))
            except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
                logger.warning("mercadobitcoin %s: resposta inesperada (%s)", code, exc)
        return quotes


class BcbProvider:
    """PTAX de venda do Banco Central (Olinda). Devolve (data, valor) ou None."""

    URL = (
        "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
        "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
        "?@dataInicial='{start:%m-%d-%Y}'&@dataFinalCotacao='{end:%m-%d-%Y}'&$format=json"
    )

    def __init__(self, client: Optional[httpx.Client] = None, today: Callable[[], date] = date.today) -> None:
        self.client = client or _client()
        self.today = today

    def fetch_usd_brl(self) -> Optional[tuple[date, Decimal]]:
        end = self.today()
        # A Olinda devolve 400 com $orderby ou nomes de parâmetro curtos: URL montada à mão.
        url = self.URL.format(start=end - timedelta(days=7), end=end)
        try:
            resp = self.client.get(url)
            resp.raise_for_status()
            last = resp.json()["value"][-1]
            when = datetime.strptime(last["dataHoraCotacao"][:10], "%Y-%m-%d").date()
            return when, _price(last["cotacaoVenda"])
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, InvalidOperation) as exc:
            logger.warning("bcb ptax: falhou (%s)", type(exc).__name__)
            return None


# ------------------------------------------------------------------ cache
@dataclass
class RefreshReport:
    updated: int = 0
    fresh: int = 0
    failed: list[str] = field(default_factory=list)
    series_updated: list[str] = field(default_factory=list)
    out_of_time: bool = False


@dataclass(frozen=True)
class PriceInfo:
    price: Decimal
    currency: str
    price_date: date
    fetched_at: datetime


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:  # SQLite devolve sem fuso
        return value.replace(tzinfo=timezone.utc)
    return value


def refresh_prices(
    session: Session,
    providers: dict[str, PriceProvider],
    bcb: Optional[BcbProvider] = None,
    budget_s: float = 8,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    clock: Clock = time.monotonic,
) -> RefreshReport:
    """Atualiza só cotações com mais de 20h, até acabar o orçamento de tempo."""
    report = RefreshReport()
    deadline = clock() + budget_s
    moment = now()

    last_fetch = dict(
        session.query(InvPrice.asset_id, func.max(InvPrice.fetched_at)).group_by(InvPrice.asset_id).all()
    )
    stale: dict[str, list[InvAsset]] = {}
    for asset in session.query(InvAsset).filter(InvAsset.price_source.isnot(None)).order_by(InvAsset.code):
        fetched = _aware(last_fetch.get(asset.id))
        if fetched is not None and moment - fetched < STALE_AFTER:
            report.fresh += 1
        else:
            stale.setdefault(asset.price_source, []).append(asset)

    for source, assets in stale.items():
        provider = providers.get(source)
        if clock() >= deadline:
            report.out_of_time = True
            report.failed += [a.code for a in assets]
            continue
        quotes = provider.fetch([a.code for a in assets], deadline=deadline) if provider else {}
        for asset in assets:
            quote = quotes.get(asset.code)
            if quote is None:
                report.failed.append(asset.code)
                continue
            if quote.currency != asset.currency:
                logger.warning("%s: cotação em %s, ativo em %s — ignorada", asset.code, quote.currency, asset.currency)
                report.failed.append(asset.code)
                continue
            row = session.get(InvPrice, (asset.id, quote.as_of))
            if row is None:
                session.add(InvPrice(asset_id=asset.id, price_date=quote.as_of, close=quote.price,
                                     currency=quote.currency, source=source, fetched_at=moment))
            else:
                row.close, row.source, row.fetched_at = quote.price, source, moment
            report.updated += 1
        if clock() >= deadline:
            report.out_of_time = True

    if bcb is not None:
        fetched = _aware(session.query(func.max(InvMarketSeries.fetched_at)).filter_by(series="USDBRL").scalar())
        if fetched is None or moment - fetched >= STALE_AFTER:
            if clock() >= deadline:
                report.out_of_time = True
            else:
                result = bcb.fetch_usd_brl()
                if result is not None:
                    ref_date, value = result
                    row = session.get(InvMarketSeries, ("USDBRL", ref_date))
                    if row is None:
                        session.add(InvMarketSeries(series="USDBRL", ref_date=ref_date, value=value, fetched_at=moment))
                    else:
                        row.value, row.fetched_at = value, moment
                    report.series_updated.append("USDBRL")
    session.flush()
    return report


def latest_prices(session: Session) -> dict[str, PriceInfo]:
    """Última cotação de cada ativo (por data do pregão)."""
    newest = (
        session.query(InvPrice.asset_id, func.max(InvPrice.price_date).label("d")).group_by(InvPrice.asset_id).subquery()
    )
    rows = (
        session.query(InvAsset.code, InvPrice)
        .join(InvPrice, InvPrice.asset_id == InvAsset.id)
        .join(newest, (newest.c.asset_id == InvPrice.asset_id) & (newest.c.d == InvPrice.price_date))
        .all()
    )
    return {code: PriceInfo(p.close, p.currency, p.price_date, _aware(p.fetched_at)) for code, p in rows}


def latest_series(session: Session, series: str) -> Optional[tuple[date, Decimal]]:
    row = (
        session.query(InvMarketSeries).filter_by(series=series).order_by(InvMarketSeries.ref_date.desc()).first()
    )
    return None if row is None else (row.ref_date, row.value)


def default_providers(brapi_token: str) -> tuple[dict[str, PriceProvider], BcbProvider]:
    client = _client()
    return (
        {
            "brapi": BrapiProvider(brapi_token, client),
            "yahoo": YahooProvider(client),
            "mercadobitcoin": MercadoBitcoinProvider(client),
        },
        BcbProvider(client),
    )
