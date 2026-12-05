"""Rotas /api do dashboard, com login, Gemini e Storage falsos."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import main, web_api
from app.db import session_scope
from app.models import FAMILY_HOUSEHOLD_ID, FuelFillup, PendingReceipt, Receipt
from app.services.extractor import ExtractionError
from app.services.storage import StorageError
from app.web_auth import WebUser

from .test_bot import FakeExtractor, jpeg_bytes

TODAY = date(2026, 9, 20)


class FakeStorage:
    configured = True

    def __init__(self, fail_delete=False):
        self.paths, self.deleted, self.fail_delete = [], [], fail_delete

    def upload(self, data, path, content_type="image/jpeg"):
        self.paths.append(path)
        return path

    def delete(self, path):
        if self.fail_delete:
            raise StorageError("fora")
        self.deleted.append(path)

    def signed_url(self, path, expires_in=3600):
        return f"https://signed/{path}"


@pytest.fixture
def api(sessions, monkeypatch):
    storage = FakeStorage()
    state = {"extractor": FakeExtractor()}
    app = main.app
    # só o login, o Storage e o Gemini são falsos: get_sessions/get_flow rodam de verdade (casa A)
    app.dependency_overrides[web_api.current_user] = lambda: WebUser(
        id="u1", email="ana@ex.com", household_id=FAMILY_HOUSEHOLD_ID, role="owner")
    app.dependency_overrides[web_api.get_storage] = lambda: storage
    app.dependency_overrides[web_api.get_extractor] = lambda: state["extractor"]
    monkeypatch.setattr(web_api, "today", lambda: TODAY)
    client = TestClient(app)
    client.storage = storage
    client.state = state
    yield client
    app.dependency_overrides.clear()


def upload(api, data, content=None, mime="image/jpeg"):
    api.state["extractor"] = FakeExtractor(data)
    return api.post("/api/receipts/upload", content=content or jpeg_bytes(), headers={"Content-Type": mime})


# ------------------------------------------------------------------ login
def test_api_requires_login(sessions):
    c = TestClient(main.app)
    assert c.get("/api/consumo").status_code == 401
    assert c.get("/api/receipts", headers={"Authorization": "Bearer "}).status_code == 401
    assert c.get("/health").status_code == 200  # bot continua aberto


def test_forbidden_email(sessions):
    def deny():
        raise web_api.HTTPException(status_code=403, detail="este usuário não tem acesso")

    main.app.dependency_overrides[web_api.current_user] = deny
    try:
        assert TestClient(main.app).get("/api/me").status_code == 403
    finally:
        main.app.dependency_overrides.clear()


def test_me(api):
    assert api.get("/api/me").json() == {"email": "ana@ex.com"}


# ------------------------------------------------------------------ notas
def test_upload_path_prefixed_by_household(api, nota1, household_a):
    assert upload(api, nota1).status_code == 201
    assert len(api.storage.paths) == 1
    assert api.storage.paths[0].startswith(f"{household_a}/")


def test_upload_matching_sum_saves(api, nota1, sessions):
    r = upload(api, nota1)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "saved"
    assert body["receipt"]["total_amount"] == "125.26"
    assert len(api.storage.paths) == 1
    with session_scope(sessions) as s:
        assert s.query(Receipt).one().telegram_chat_id is None


def test_upload_duplicate(api, nota1):
    upload(api, nota1)
    assert upload(api, nota1).json()["status"] == "duplicate"


def test_upload_mismatch_then_resolve(api, nota2, sessions):
    nota2["items"].pop()  # faltou um item: soma 51,46 x total 64,45
    body = upload(api, nota2).json()
    assert body["status"] == "pending"
    p = body["pending"]
    assert p["items"] and p["items_sum"] and p["id"]
    with session_scope(sessions) as s:
        assert s.query(PendingReceipt).one().chat_id is None

    saved = api.post(f"/api/receipts/pending/{p['id']}", json={"action": "sum"}).json()
    assert saved["status"] == "saved"
    assert api.post(f"/api/receipts/pending/{p['id']}", json={"action": "sum"}).json()["status"] == "resolved"
    assert api.post(f"/api/receipts/pending/{p['id']}", json={"action": "xx"}).status_code == 422


def test_bot_pending_is_not_visible_to_site(api, nota2, sessions):
    with session_scope(sessions) as s:
        s.add(PendingReceipt(chat_id=111, extraction=nota2))
        s.flush()
        pid = s.query(PendingReceipt).one().id
    assert api.post(f"/api/receipts/pending/{pid}", json={"action": "discard"}).status_code == 404


def test_upload_rejects_bad_input(api):
    assert api.post("/api/receipts/upload", content=b"x", headers={"Content-Type": "text/plain"}).status_code == 415
    assert api.post("/api/receipts/upload", content=b"", headers={"Content-Type": "image/jpeg"}).status_code == 422
    big = b"0" * (web_api.MAX_UPLOAD_BYTES + 1)
    assert api.post("/api/receipts/upload", content=big, headers={"Content-Type": "image/jpeg"}).status_code == 413


def test_upload_extraction_error(api):
    api.state["extractor"] = FakeExtractor(error=ExtractionError("Gemini sem cota"))
    body = api.post("/api/receipts/upload", content=jpeg_bytes(), headers={"Content-Type": "image/jpeg"}).json()
    assert body == {**body, "status": "error", "error": "Gemini sem cota"}


def test_receipt_list_detail_patch_delete(api, nota1, sessions):
    rid = upload(api, nota1).json()["receipt"]["id"]
    month = api.get("/api/receipts?month=2026-09").json()
    assert month["total"] == "125.26" and month["receipts"][0]["items_count"] == 16

    d = api.get(f"/api/receipts/{rid}").json()
    assert d["image_url"].startswith("https://signed/") and len(d["items"]) == 16
    assert api.patch(f"/api/receipts/{rid}", json={"category": "combustivel"}).json()["category"] == "Combustível"
    assert api.patch(f"/api/receipts/{rid}", json={"category": "farmacia"}).status_code == 422
    assert api.get("/api/consumo?period=mes&ref=2026-09-10").json()["combustivel"] == "125.26"

    r = api.delete(f"/api/receipts/{rid}")
    assert r.json() == {"deleted": True, "image_deleted": True}
    assert api.storage.deleted == api.storage.paths
    assert api.get(f"/api/receipts/{rid}").status_code == 404
    assert api.delete(f"/api/receipts/{rid}").status_code == 404
    with session_scope(sessions) as s:
        assert s.query(Receipt).count() == 0


def test_delete_receipt_survives_storage_failure(api, nota1):
    rid = upload(api, nota1).json()["receipt"]["id"]
    api.storage.fail_delete = True
    assert api.delete(f"/api/receipts/{rid}").json() == {"deleted": True, "image_deleted": False}


def test_stores_products_and_history(api, nota1, nota2):
    upload(api, nota1)
    second = deepcopy(nota2)
    second["items"].pop()
    body = upload(api, second).json()
    api.post(f"/api/receipts/pending/{body['pending']['id']}", json={"action": "total"})
    stores = api.get("/api/stores?month=2026-09&category=Mercado").json()
    assert stores[0]["count"] == 2
    products = api.get("/api/products?month=2026-09").json()
    key = products[0]["key"]
    h = api.get("/api/products/history", params={"key": key}).json()
    assert h["purchases"] and h["this_month"]["total"] != "0.00"
    assert h["duration"]["status"] == "poucos_dados" and h["by_store"]
    assert api.get("/api/products?month=2026-09&q=ketchup").json()[0]["name"].startswith("KETCHUP")


# ------------------------------------------------------------------ consumo e combustível
def test_consumo_week_and_month(api, nota1):
    upload(api, nota1)  # nota de 01/09/2026 (terça)
    week = api.get("/api/consumo?period=semana&ref=2026-09-01").json()
    assert week["start"] == "2026-08-31" and week["end"] == "2026-09-06"
    assert week["mercado"] == "125.26" and week["total"] == "125.26" and week["combustivel"] == "0.00"
    assert week["top_items"] and week["receipts_count"] == 1
    assert api.get("/api/consumo?period=semana&ref=2026-09-08").json()["previous"]["total"] == "125.26"
    assert api.get("/api/consumo?period=ano").status_code == 422
    assert api.get("/api/consumo?ref=ontem").status_code == 422


def test_fuel_by_text_list_and_delete(api, sessions):
    r = api.post("/api/fuel", json={"text": "abasteci 40L a 6,19 no Shell Centro"})
    assert r.status_code == 201
    fill = r.json()
    assert fill == {**fill, "liters": "40.00", "price_per_liter": "6.19", "total": "247.60",
                    "station": "Shell Centro", "source": "texto", "date": "2026-09-20"}
    api.post("/api/fuel", json={"text": "abasteci 250 a 5,99 no Ale"})
    data = api.get("/api/fuel").json()
    assert len(data["fillups"]) == 2
    assert data["cheapest_station"]["station"] == "Ale"
    assert api.get("/api/consumo?period=mes&ref=2026-09-01").json()["combustivel"] == "497.60"
    assert api.post("/api/fuel", json={"text": "abasteci muito"}).status_code == 422
    assert api.delete(f"/api/fuel/{fill['id']}").status_code == 200
    assert api.delete(f"/api/fuel/{fill['id']}").status_code == 404
    with session_scope(sessions) as s:
        assert s.query(FuelFillup).count() == 1


# ------------------------------------------------------------------ carteira
def test_portfolio_without_policy(api):
    r = api.get("/api/portfolio")
    assert r.status_code == 409 and "política" in r.json()["error"]
    assert api.get("/api/goals").status_code == 409


def test_money_json():
    assert web_api.to_json(Decimal("10")) == "10.00"
    assert web_api.to_json(Decimal("0.123456")) == "0.123456"
    assert web_api.to_json({"d": date(2026, 9, 1)}) == {"d": "2026-09-01"}
    from datetime import datetime, timezone

    # 02:30 UTC ainda é dia 1º em São Paulo
    assert web_api.to_json(datetime(2026, 9, 2, 2, 30, tzinfo=timezone.utc)) == "2026-09-01T23:30:00-03:00"


def test_portfolio_and_goals_with_policy(api, sessions):
    import yaml

    from app.invest import repository as inv_repo
    from app.models import InvAsset, InvMarketSeries, InvPrice

    from .conftest import ROOT
    from .test_invest_bot import NOW, PRICES

    data = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, data, with_positions=True)
        assets = {a.code: a for a in s.query(InvAsset)}
        for code, (price, cur) in PRICES.items():
            s.add(InvPrice(asset_id=assets[code].id, price_date=date(2026, 10, 22), close=Decimal(price),
                           currency=cur, source="teste", fetched_at=NOW))
        s.add(InvMarketSeries(series="USDBRL", ref_date=date(2026, 10, 22), value=Decimal("5.40"), fetched_at=NOW))
    p = api.get("/api/portfolio").json()
    assert Decimal(p["total"]) > 0 and p["prices_to"] == "2026-10-22"
    assert any(g["classes"] for g in p["goals"])
    g = api.get("/api/goals").json()
    assert {x["kind"] for x in g["goals"]} >= {"reserva", "longo_prazo"}
    assert Decimal(g["monthly_total"]) > 0
