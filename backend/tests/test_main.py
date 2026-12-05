from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(sessions, monkeypatch):
    bot = MagicMock()
    monkeypatch.setattr(main, "get_bot", lambda: bot)
    return TestClient(main.app), bot


def test_health(client):
    c, _ = client
    body = c.get("/health").json()
    assert body["status"] == "ok"
    assert body["config"]["allowed_chats"] == 1
    assert "123:TEST" not in str(body)  # nunca expõe segredos


def test_webhook_requires_secret_header(client):
    c, bot = client
    assert c.post("/webhook/telegram", json={"update_id": 1}).status_code == 403
    assert (
        c.post(
            "/webhook/telegram",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "errado"},
        ).status_code
        == 403
    )
    # o segredo na query string (bug antigo) não vale
    assert c.post("/webhook/telegram?x_telegram_bot_api_secret_token=segredo-de-teste", json={}).status_code == 403
    bot.handle_update.assert_not_called()


def test_webhook_accepts_valid_secret(client):
    c, bot = client
    resp = c.post(
        "/webhook/telegram",
        json={"update_id": 5, "message": {"chat": {"id": 111}, "text": "/start"}},
        headers={"X-Telegram-Bot-Api-Secret-Token": "segredo-de-teste"},
    )
    assert resp.status_code == 200
    bot.handle_update.assert_called_once()


def test_webhook_returns_200_even_if_bot_crashes(client):
    c, bot = client
    bot.handle_update.side_effect = RuntimeError("banco fora do ar")
    resp = c.post(
        "/webhook/telegram",
        json={"update_id": 6, "message": {"chat": {"id": 111}, "text": "oi"}},
        headers={"X-Telegram-Bot-Api-Secret-Token": "segredo-de-teste"},
    )
    assert resp.status_code == 200
    bot.tg.send_message.assert_called_once()


def test_keep_alive_requires_cron_secret(client):
    c, _ = client
    assert c.get("/cron/keep-alive").status_code == 401
    resp = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "alive"


def test_keep_alive_refreshes_prices(client, monkeypatch):
    c, _ = client
    calls = []

    def fake_refresh(session, providers, bcb, budget_s):
        calls.append(budget_s)
        from app.invest.prices import RefreshReport

        return RefreshReport(updated=3, failed=["XPTO3"], series_updated=["USDBRL"])

    monkeypatch.setattr(main, "refresh_prices", fake_refresh)
    monkeypatch.setattr(main, "price_providers", lambda: ({}, None))
    body = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"}).json()
    assert calls == [main.CRON_PRICE_BUDGET_S]
    assert body["prices"] == {"updated": 3, "failed": ["XPTO3"], "series": ["USDBRL"], "out_of_time": False}


def test_keep_alive_survives_price_failure(client, monkeypatch):
    c, _ = client

    def boom(*a, **k):
        raise RuntimeError("brapi fora")

    monkeypatch.setattr(main, "refresh_prices", boom)
    monkeypatch.setattr(main, "price_providers", lambda: ({}, None))
    resp = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"})
    assert resp.status_code == 200
    assert resp.json()["prices"] == {"error": "RuntimeError"}


def test_keep_alive_reads_real_tables(client):
    c, _ = client
    body = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"}).json()
    # o Supabase conta "atividade de usuário": consulta em tabela de verdade, não só select 1
    assert body["receipts"] == 0
    assert body["holdings"] == 0


def test_keep_alive_counts_all_households(client, sessions, sessions_b):
    from datetime import datetime, timezone
    from decimal import Decimal

    from app.db import session_scope
    from app.models import Receipt

    for factory in (sessions, sessions_b):  # uma nota na casa A e outra na casa B
        with session_scope(factory) as s:
            s.add(Receipt(purchased_at=datetime(2026, 11, 1, tzinfo=timezone.utc), total_amount=Decimal("10")))
    c, _ = client
    body = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"}).json()
    assert body["receipts"] == 2


def test_keep_alive_pings_extra_databases_without_leaking_urls(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("KEEPALIVE_DATABASE_URLS", "sqlite://, postgresql://u:senha@host-que-nao-existe:1/db")
    main.get_settings.cache_clear()
    pinged = []

    def fake_ping(url):
        pinged.append(url)
        if "host-que-nao-existe" in url:
            raise RuntimeError("fora do ar")

    monkeypatch.setattr(main, "ping_database", fake_ping)
    try:
        body = c.get("/cron/keep-alive", headers={"Authorization": "Bearer cron-test"}).json()
    finally:
        monkeypatch.delenv("KEEPALIVE_DATABASE_URLS")
        main.get_settings.cache_clear()
    assert len(pinged) == 2
    assert body["extra_databases"] == {"ok": 1, "failed": [2]}
    assert "senha" not in str(body)


def test_ping_database_runs_queries():
    main.ping_database("sqlite://")  # não levanta


def test_health_reports_invest_keys_without_values(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("BRAPI_TOKEN", "segredo-brapi")
    main.get_settings.cache_clear()
    try:
        body = c.get("/health").json()
    finally:
        monkeypatch.delenv("BRAPI_TOKEN")
        main.get_settings.cache_clear()
    assert body["config"]["brapi"] is True
    assert "segredo-brapi" not in str(body)
