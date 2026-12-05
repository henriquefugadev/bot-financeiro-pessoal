"""Isolamento por casa em todas as rotas /api: logado como B, nada de A aparece nem muda.

Toda rota /api precisa estar em uma das tabelas de cobertura abaixo
(`test_every_api_route_is_covered`): rota nova obriga a escrever o teste de isolamento dela.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import date
from decimal import Decimal

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from fastapi.routing import APIRoute

from app import main, web_api
from app.db import session_scope
from app.models import FuelFillup, HouseholdMember, InvGoal, PendingReceipt, Receipt, Store
from app.web_auth import SupabaseAuth, WebUser, household_lookup

from .conftest import ROOT
from .test_bot import FakeExtractor, jpeg_bytes
from .test_web_api import TODAY, FakeStorage

MONTH = "2026-09"
STATION_A = "Posto Zebra"  # posto que só a casa A usa
FUEL_TOTAL_A = "247.60"

# ------------------------------------------------------------------ tabelas de cobertura
# (método, caminho do router) -> como chamar como B; "{...}" vira o id do registro de A.
LISTS = {
    ("GET", "/api/me"): "/api/me",
    ("GET", "/api/consumo"): "/api/consumo?period=mes&ref=2026-09-01",
    ("GET", "/api/fuel"): "/api/fuel?months=60",
    ("GET", "/api/receipts"): f"/api/receipts?month={MONTH}",
    ("GET", "/api/stores"): f"/api/stores?month={MONTH}",
    ("GET", "/api/products"): f"/api/products?month={MONTH}",
    ("GET", "/api/products/history"): "/api/products/history?key={product_key}",
    ("GET", "/api/portfolio"): "/api/portfolio",
    ("GET", "/api/goals"): "/api/goals",
}

# rotas com {id}: B usa o id de A e tem que receber 404
BY_ID = {
    ("GET", "/api/receipts/{receipt_id}"): ("/api/receipts/{receipt}", None),  # inclui a foto (URL assinada)
    ("PATCH", "/api/receipts/{receipt_id}"): ("/api/receipts/{receipt}", {"category": "Mercado"}),
    ("DELETE", "/api/receipts/{receipt_id}"): ("/api/receipts/{receipt}", None),
    ("POST", "/api/receipts/pending/{pending_id}"): ("/api/receipts/pending/{pending}", {"action": "discard"}),
    ("DELETE", "/api/fuel/{fillup_id}"): ("/api/fuel/{fillup}", None),
}

# criação: o que B cria fica na casa B
CREATES = {
    ("POST", "/api/fuel"): {"text": "abasteci 11L a 5,00 no Coala"},
    ("POST", "/api/receipts/upload"): None,  # nota de teste via extrator falso
}


def _walk(routes, prefix: str = ""):
    """(métodos, caminho completo) de cada rota, somando o prefixo de cada include_router."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r.methods, prefix + r.path
        inner = getattr(r, "original_router", None)  # FastAPI novo embrulha o include_router
        if inner is not None:
            ctx = getattr(r, "include_context", None)
            yield from _walk(inner.routes, prefix + (getattr(ctx, "prefix", "") or ""))


def api_routes(app=None) -> set[tuple[str, str]]:
    out = set()
    for methods, path in _walk((app or main.app).routes):
        if path.startswith("/api/"):
            out |= {(m, path) for m in methods if m != "HEAD"}
    assert out, "não achei nenhuma rota /api (mudou o jeito do FastAPI guardar rotas?)"
    return out


def test_route_walker_sees_include_prefixes():
    """Se o FastAPI mudar o jeito de guardar prefixo, isto falha alto (e não some rota do teste)."""
    from fastapi import APIRouter, FastAPI

    neto = APIRouter(prefix="/sub")
    neto.get("/x")(lambda: None)
    filho = APIRouter()
    filho.get("/novo")(lambda: None)
    filho.include_router(neto, prefix="/mid")
    app = FastAPI()
    app.include_router(filho, prefix="/api")
    app.get("/api/direta")(lambda: None)
    found = api_routes(app)
    assert found == {("GET", "/api/novo"), ("GET", "/api/mid/sub/x"), ("GET", "/api/direta")}
    assert {p for _, p in found} == {p for p in app.openapi()["paths"]}
    # e no app de verdade bate com o que o OpenAPI publica
    assert {p for _, p in api_routes()} == {p for p in main.app.openapi()["paths"] if p.startswith("/api/")}


def test_every_api_route_is_covered():
    covered = set(LISTS) | set(BY_ID) | set(CREATES)
    missing = api_routes() - covered
    assert not missing, f"rota /api sem teste de isolamento: {sorted(missing)}"
    assert not covered - api_routes(), "tabela de cobertura com rota que não existe mais"


# ------------------------------------------------------------------ fixture
class Clients:
    def __init__(self, a: TestClient, b: TestClient, storage: FakeStorage, state: dict):
        self.a, self.b, self.storage, self.state = a, b, storage, state


@pytest.fixture
def clients(sessions, household_a, household_b, monkeypatch):
    storage = FakeStorage()
    storage.signed = []
    orig_signed = storage.signed_url

    def signed_url(path, expires_in=3600):
        storage.signed.append(path)
        return orig_signed(path, expires_in)

    storage.signed_url = signed_url
    state = {"extractor": FakeExtractor()}
    users = {
        "a": WebUser(id=str(uuid.uuid4()), email="a@ex.com", household_id=household_a, role="owner"),
        "b": WebUser(id=str(uuid.uuid4()), email="b@ex.com", household_id=household_b, role="owner"),
    }
    who = {"now": "a"}

    app = main.app
    app.dependency_overrides[web_api.current_user] = lambda: users[who["now"]]
    app.dependency_overrides[web_api.get_storage] = lambda: storage
    app.dependency_overrides[web_api.get_extractor] = lambda: state["extractor"]
    monkeypatch.setattr(web_api, "today", lambda: TODAY)

    class As(TestClient):
        """Cliente que troca o usuário logado antes de cada requisição."""

        def __init__(self, name):
            super().__init__(app)
            self.name = name

        def request(self, *args, **kwargs):
            who["now"] = self.name
            return super().request(*args, **kwargs)

    yield Clients(As("a"), As("b"), storage, state)
    app.dependency_overrides.clear()


def upload(client, clients, data):
    clients.state["extractor"] = FakeExtractor(data)
    return client.post("/api/receipts/upload", content=jpeg_bytes(), headers={"Content-Type": "image/jpeg"})


@pytest.fixture
def data_a(clients, sessions, nota1, nota2):
    """Casa A com nota (itens + foto), pendência, abastecimento e carteira."""
    a = clients.a
    receipt = upload(a, clients, nota1).json()["receipt"]
    assert a.patch(f"/api/receipts/{receipt['id']}", json={"category": "Combustível"}).status_code == 200
    second = deepcopy(nota2)
    second["items"].pop()
    pending = upload(a, clients, second).json()["pending"]
    fillup = a.post("/api/fuel", json={"text": f"abasteci 40L a 6,19 no {STATION_A}"}).json()

    from app.invest import repository as inv_repo
    from app.models import InvAsset, InvMarketSeries, InvPrice

    from .test_invest_bot import NOW, PRICES

    policy = yaml.safe_load((ROOT / "politica.example.yaml").read_text(encoding="utf-8"))
    with session_scope(sessions) as s:
        inv_repo.upsert_policy(s, policy, with_positions=True)
        assets = {x.code: x for x in s.query(InvAsset)}
        for code, (price, cur) in PRICES.items():
            s.add(InvPrice(asset_id=assets[code].id, price_date=date(2026, 9, 18), close=Decimal(price),
                           currency=cur, source="teste", fetched_at=NOW))
        s.add(InvMarketSeries(series="USDBRL", ref_date=date(2026, 9, 18), value=Decimal("5.40"), fetched_at=NOW))
        goal_names = [g.name for g in s.query(InvGoal)]
        store = s.query(Store).one()
        r = s.get(Receipt, uuid.UUID(receipt["id"]))
        items = [(str(i.id), i.product_name, i.normalized_name) for i in r.items]
    assert a.get("/api/portfolio").status_code == 200  # A enxerga a própria carteira
    assert goal_names

    return {
        "ids": {"receipt": receipt["id"], "pending": pending["id"], "fillup": fillup["id"],
                "store": str(store.id), "product_key": items[0][2]},
        "secrets": [receipt["id"], pending["id"], fillup["id"], str(store.id), store.name,
                    STATION_A, FUEL_TOTAL_A, "125.26",
                    *(i[0] for i in items), *(i[1] for i in items), *goal_names],
        "image_path": r.image_path,
    }


def fill(path: str, ids: dict) -> str:
    return path.format(**ids)


# ------------------------------------------------------------------ testes
def test_lists_of_b_never_contain_a(clients, data_a):
    # A vê os próprios dados (o teste não passa por estar tudo vazio)
    assert STATION_A in clients.a.get("/api/fuel").text
    for (method, _), path in LISTS.items():
        url = fill(path, data_a["ids"])
        r = clients.b.request(method, url)
        assert r.status_code in (200, 409), (path, r.status_code, r.text)
        # o que B mandou na própria URL (ex.: ?name=Zebra) pode voltar no eco; o resto não
        leaked = [x for x in data_a["secrets"] if x.lower() in r.text.lower() and x.lower() not in url.lower()]
        assert not leaked, f"{path} mostrou dado da casa A pra B: {leaked}"
    assert clients.storage.signed == []
    assert clients.b.get("/api/fuel").json()["fillups"] == []


def snapshot_a(system_sessions, ids) -> dict:
    with session_scope(system_sessions) as s:
        r = s.get(Receipt, uuid.UUID(ids["receipt"]))
        f = s.get(FuelFillup, uuid.UUID(ids["fillup"]))
        p = s.get(PendingReceipt, uuid.UUID(ids["pending"]))
        return {
            "receipt": r and (r.category, r.total_amount, r.image_path, len(r.items)),
            "fillup": f and (f.total, f.station_name),
            "pending": p and (p.status, p.receipt_id),
        }


def test_b_cannot_touch_a_by_id(clients, data_a, system_sessions):
    before = snapshot_a(system_sessions, data_a["ids"])
    assert all(before.values())
    for (method, _), (path, body) in BY_ID.items():
        r = clients.b.request(method, fill(path, data_a["ids"]), json=body)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
        assert "signed" not in r.text and data_a["image_path"] not in r.text
    assert snapshot_a(system_sessions, data_a["ids"]) == before
    assert clients.storage.signed == []  # nenhuma URL da foto de A foi assinada pra B
    assert clients.storage.deleted == []  # nem a foto apagada
    # A continua enxergando e mexendo no que é seu
    assert clients.a.get(f"/api/receipts/{data_a['ids']['receipt']}").json()["image_url"].startswith("https://signed/")


def test_b_creates_land_in_b(clients, data_a, nota1, system_sessions, household_a, household_b):
    b = clients.b
    for (method, path), body in CREATES.items():
        if path == "/api/receipts/upload":
            r = upload(b, clients, nota1)  # a mesma nota de A: na casa B não é duplicada
            assert r.json()["status"] == "saved", r.text
        else:
            r = b.request(method, path, json=body)
        assert r.status_code == 201, (path, r.text)
    # foto da nota de B fica na pasta de B (a casa injetada é a do usuário, não a da família)
    assert clients.storage.paths[-1].startswith(f"{household_b}/")
    with session_scope(system_sessions) as s:
        assert [f.station_name for f in s.query(FuelFillup).filter_by(household_id=household_b)] == ["Coala"]
        assert s.query(Receipt).filter_by(household_id=household_b).count() == 1
        assert s.query(Store).filter_by(household_id=household_b).count() == 1
    assert "Coala" not in clients.a.get("/api/fuel").text
    assert len(clients.a.get(f"/api/receipts?month={MONTH}").json()["receipts"]) == 1


# ------------------------------------------------------------------ login de verdade -> casa
def confirmed(user_id):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        200, json={"id": user_id, "email": "novo@ex.com", "email_confirmed_at": "2026-11-01T10:00:00Z"})))


@pytest.fixture
def real_login(clean_db, monkeypatch):
    """Login passando pelo SupabaseAuth com o lookup de produção (sem sobrescrever current_user)."""

    def use(user_id):
        auth = SupabaseAuth("https://x.supabase.co", "k", household_lookup(clean_db), client=confirmed(user_id))
        monkeypatch.setattr(web_api, "get_auth", lambda: auth)
        return TestClient(main.app)

    yield use
    main.app.dependency_overrides.clear()


def test_confirmed_login_without_household_is_403(real_login, household_a):
    c = real_login(str(uuid.uuid4()))
    for path in ("/api/me", "/api/consumo", "/api/receipts"):
        r = c.get(path, headers={"Authorization": "Bearer tok"})
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"] == "sua conta ainda não está ligada a uma casa"


def test_login_resolves_member_household(real_login, system_sessions, sessions, household_b, monkeypatch):
    monkeypatch.setattr(web_api, "today", lambda: TODAY)
    uid = uuid.uuid4()
    with session_scope(system_sessions) as s:
        s.add(HouseholdMember(household_id=household_b, user_id=uid, email="novo@ex.com", role="member"))
    with session_scope(sessions) as s:  # casa A tem um abastecimento
        s.add(FuelFillup(filled_on=TODAY, liters=Decimal("40"), price_per_liter=Decimal("6.19"),
                         total=Decimal(FUEL_TOTAL_A), station_name=STATION_A, source="texto"))
    c = real_login(str(uid))
    h = {"Authorization": "Bearer tok"}
    assert c.get("/api/me", headers=h).json() == {"email": "novo@ex.com"}
    assert c.get("/api/fuel", headers=h).json()["fillups"] == []
    r = c.post("/api/fuel", headers=h, json={"text": "abasteci 10L a 6 no Ipiranga"})
    assert r.status_code == 201
    with session_scope(system_sessions) as s:
        assert s.query(FuelFillup).filter_by(household_id=household_b).one().station_name == "Ipiranga"
