"""Spike (I1, tarefa 1): compara fontes de cotação antes de escrever os providers.

Uso (na raiz do repositório):
    python backend/scripts/spike_cotacoes.py
    python backend/scripts/spike_cotacoes.py --b3 BOVA11 --eua VOO

Busca 1 ticker B3 (brapi; usa BRAPI_TOKEN do .env se existir), 1 ETF americano
em 2 fontes (Yahoo, Nasdaq; Stooq saiu do ar: 404), BTC em BRL em 2 fontes e a PTAX do dólar (BCB Olinda).
Imprime preço, data/hora do dado e latência. Não grava nada.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import _path  # noqa: F401
import httpx

from app import config  # noqa: F401  (carrega o .env)

UA = {"User-Agent": "Mozilla/5.0 (finance-bot spike)"}


def _ts(value: float) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat(timespec="minutes")


def brapi(client: httpx.Client, code: str) -> tuple[Any, str]:
    params = {"token": os.environ["BRAPI_TOKEN"]} if os.environ.get("BRAPI_TOKEN") else {}
    r = client.get(f"https://brapi.dev/api/quote/{code}", params=params)
    r.raise_for_status()
    q = r.json()["results"][0]
    return f"{q['regularMarketPrice']} {q.get('currency', 'BRL')}", str(q.get("regularMarketTime"))


def yahoo(client: httpx.Client, code: str) -> tuple[Any, str]:
    r = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{code}", params={"range": "1d", "interval": "1d"})
    r.raise_for_status()
    meta = r.json()["chart"]["result"][0]["meta"]
    return f"{meta['regularMarketPrice']} {meta['currency']}", _ts(meta["regularMarketTime"])


def nasdaq(client: httpx.Client, code: str) -> tuple[Any, str]:
    r = client.get(f"https://api.nasdaq.com/api/quote/{code}/info", params={"assetclass": "etf"})
    r.raise_for_status()
    d = r.json()["data"]["primaryData"]
    return f"{d['lastSalePrice']} USD", d["lastTradeTimestamp"]


def sgs_dolar(client: httpx.Client, _: str) -> tuple[Any, str]:
    r = client.get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.1/dados/ultimos/1", params={"formato": "json"})
    r.raise_for_status()
    v = r.json()[-1]
    return f"{v['valor']} BRL/USD", v["data"]


def coingecko(client: httpx.Client, _: str) -> tuple[Any, str]:
    r = client.get(
        "https://api.coingecko.com/api/v3/simple/price",
        params={"ids": "bitcoin", "vs_currencies": "brl", "include_last_updated_at": "true"},
    )
    r.raise_for_status()
    b = r.json()["bitcoin"]
    return f"{b['brl']} BRL", _ts(b["last_updated_at"])


def mercado_bitcoin(client: httpx.Client, _: str) -> tuple[Any, str]:
    r = client.get("https://api.mercadobitcoin.net/api/v4/tickers", params={"symbols": "BTC-BRL"})
    r.raise_for_status()
    t = r.json()[0]
    return f"{t['last']} BRL", _ts(int(t["date"]))


def ptax(client: httpx.Client, _: str) -> tuple[Any, str]:
    end = date.today()
    start = end - timedelta(days=7)
    url = (
        "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
        "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
        f"?@dataInicial='{start:%m-%d-%Y}'&@dataFinalCotacao='{end:%m-%d-%Y}'&$format=json"
    )
    # Olinda recusa (400) parâmetros com nome curto ou $orderby; URL montada à mão.
    r = client.get(url)
    r.raise_for_status()
    v = r.json()["value"][-1]
    return f"{v['cotacaoVenda']} BRL/USD (venda)", v["dataHoraCotacao"]


def run(name: str, fn: Callable[[httpx.Client, str], tuple[Any, str]], client: httpx.Client, code: str) -> None:
    t0 = time.perf_counter()
    try:
        price, when = fn(client, code)
        ms = (time.perf_counter() - t0) * 1000
        print(f"  {name:<16} {code:<8} {price:<28} dado: {when:<26} {ms:6.0f} ms")
    except Exception as exc:  # noqa: BLE001 — spike: só reporta
        ms = (time.perf_counter() - t0) * 1000
        print(f"  {name:<16} {code:<8} FALHOU: {type(exc).__name__}: {str(exc)[:80]} ({ms:.0f} ms)")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--b3", default="PETR4", help="ticker B3 (sem token a brapi só libera alguns, ex: PETR4)")
    p.add_argument("--eua", default="VOO", help="ação/ETF americano")
    a = p.parse_args()

    print(f"BRAPI_TOKEN: {'sim' if os.environ.get('BRAPI_TOKEN') else 'não'}\n")
    with httpx.Client(timeout=10, headers=UA, follow_redirects=True) as c:
        print("B3")
        run("brapi", brapi, c, a.b3)
        print("EUA")
        run("yahoo", yahoo, c, a.eua)
        run("nasdaq", nasdaq, c, a.eua)
        print("BTC/BRL")
        run("coingecko", coingecko, c, "BTC")
        run("mercadobitcoin", mercado_bitcoin, c, "BTC")
        print("Dólar")
        run("bcb-ptax", ptax, c, "USDBRL")
        run("bcb-sgs-1", sgs_dolar, c, "USDBRL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
