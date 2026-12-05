"""Dados FICTÍCIOS de consumo para demo e desenvolvimento (nunca rodar em banco real).

Seis meses de compras com nomes abreviados como nas notas de verdade, ovos a cada
~12 dias (para a pergunta "quanto dura uma cartela de ovo?"), preços variando entre
mercados e abastecimentos em três postos. Usado por scripts/dev_web.py e pelo
servidor MCP com --demo.
"""
from __future__ import annotations

import random
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import sessionmaker

from app.db import session_scope
from app.models import FAMILY_HOUSEHOLD_ID, FuelFillup, Household, Receipt, ReceiptItem, Store
from app.rag.index import index_products
from app.repository import normalize_product_name, normalize_store_name
from app.tenant import system_factory, tenant_factory

SP = ZoneInfo("America/Sao_Paulo")
C2 = Decimal("0.01")

STORES = ["SUPERMERCADO BOM PRECO", "ATACADAO DO BAIRRO", "MERCADINHO DA ESQUINA"]
STATIONS = ["Posto Shell Centro", "Auto Posto Ipiranga Av. Brasil", "Posto Ale Rodovia"]

# nome na nota, unidade, preço base, categoria, a cada quantos dias (aprox.), quantidade
BASKET = [
    ("OVO BCO EXT C/30", "UN", "18.90", "Carnes e ovos", 12, 1),
    ("LEITE INTEG ITALAC 1L", "UN", "4.99", "Laticínios", 7, 6),
    ("CAFE PILAO TRAD 500G", "UN", "21.90", "Mercearia", 20, 1),
    ("ARROZ TIO JOAO T1 5KG", "UN", "27.90", "Mercearia", 30, 1),
    ("FEIJAO CARIOCA KICALDO 1KG", "UN", "8.79", "Mercearia", 15, 1),
    ("PAPEL HIG NEVE FL DUPLA 12UN", "UN", "22.90", "Higiene", 25, 1),
    ("DET YPE NEUTRO 500ML", "UN", "2.69", "Limpeza", 14, 2),
    ("HORT.BANANA PRATA KG", "KG", "6.99", "Hortifruti", 7, Decimal("1.2")),
    ("HORT.TOMATE ITALIANO KG", "KG", "8.49", "Hortifruti", 7, Decimal("0.8")),
    ("CONG. FILE DE COXASOBRE IQF 1KG", "UN", "17.99", "Congelados", 10, 1),
    ("R. QUEIJO MUSSARELA BARRA KG", "KG", "38.99", "Laticínios", 14, Decimal("0.4")),
    ("PAO FRANCES KG", "KG", "14.90", "Padaria", 4, Decimal("0.5")),
    ("CERV HEINEKEN LT 350ML", "UN", "4.79", "Bebidas", 14, 6),
    ("ACHOC OVOMALTINE 400G", "UN", "14.50", "Mercearia", 30, 1),
]


def seed_demo(factory: sessionmaker, embedder=None, today: date | None = None, months: int = 6) -> uuid.UUID:
    """Cria a casa da família (fictícia) com notas e abastecimentos. Devolve o id da casa."""
    rnd = random.Random(42)  # sempre os mesmos dados
    today = today or date.today()
    start = today - timedelta(days=30 * months)
    with session_scope(system_factory(factory)) as s:
        if s.get(Household, FAMILY_HOUSEHOLD_ID) is None:
            s.add(Household(id=FAMILY_HOUSEHOLD_ID, name="Família (fictícia)", billing_status="courtesy",
                            modules={"investments": True}))
    sessions = tenant_factory(factory, FAMILY_HOUSEHOLD_ID)
    with session_scope(sessions) as s:
        stores = [Store(name=n, normalized_name=normalize_store_name(n)) for n in STORES]
        s.add_all(stores)
        next_buy = {name: start + timedelta(days=rnd.randint(0, every)) for name, _, _, _, every, _ in BASKET}
        day = start
        while day <= today:
            if day.weekday() in (2, 5):  # quarta e sábado: dia de mercado
                store_idx = rnd.choice([0, 0, 1, 2])
                factor = Decimal(("1.00", "0.92", "1.08")[store_idx])
                r = Receipt(store=stores[store_idx], purchased_at=datetime(day.year, day.month, day.day, 18, 30,
                                                                             tzinfo=SP),
                            total_amount=Decimal(0), category="Mercado", confirmation_mode="auto",
                            extraction_confirmed=True)
                total = Decimal(0)
                for name, unit, price, cat, every, qty in BASKET:
                    if next_buy[name] > day:
                        continue
                    q = Decimal(str(qty))
                    p = (Decimal(price) * factor * Decimal(str(rnd.uniform(0.95, 1.06)))).quantize(C2)
                    t = (q * p).quantize(C2)
                    total += t
                    r.items.append(ReceiptItem(line_number=len(r.items) + 1, product_name=name,
                                               normalized_name=normalize_product_name(name), quantity=q,
                                               unit=unit, unit_price=p, total_price=t, category=cat))
                    next_buy[name] = day + timedelta(days=every + rnd.randint(-2, 3))
                if r.items:
                    r.total_amount = r.items_sum = total
                    s.add(r)
            if day.toordinal() % 9 == 0:  # abastece a cada 9 dias
                station = rnd.randrange(3)
                price = (Decimal(("6.19", "6.09", "5.97")[station])
                         + Decimal(str(rnd.uniform(-0.15, 0.20)))).quantize(Decimal("0.001"))
                liters = Decimal(str(rnd.randint(30, 45)))
                s.add(FuelFillup(filled_on=day, liters=liters, price_per_liter=price,
                                 total=(liters * price).quantize(C2), station_name=STATIONS[station],
                                 fuel_type="gasolina", source="texto"))
            day += timedelta(days=1)
        if embedder is not None:
            s.flush()
            index_products(s, embedder)
    return FAMILY_HOUSEHOLD_ID


def seed_demo_investments(factory: sessionmaker, today: date | None = None) -> None:
    """Carteira fictícia: a política de exemplo (politica.example.yaml) + cotações inventadas."""
    from pathlib import Path

    import yaml

    from app.invest import repository as inv_repo
    from app.models import InvAsset, InvMarketSeries, InvPrice

    today = today or date.today()
    example = Path(__file__).resolve().parents[2] / "politica.example.yaml"
    with session_scope(tenant_factory(factory, FAMILY_HOUSEHOLD_ID)) as s:
        inv_repo.upsert_policy(s, yaml.safe_load(example.read_text(encoding="utf-8")), with_positions=True)
        assets = {a.code: a for a in s.query(InvAsset)}
        prices = {"ACAO_A": ("36", "BRL"), "ACAO_B": ("52", "BRL"), "BOVA11": ("130", "BRL"), "FII_A": ("9.8", "BRL"),
                  "FII_B": ("160", "BRL"), "ETF_EUA": ("540", "USD"), "BTC": ("600000", "BRL")}
        for code, (price, cur) in prices.items():
            if code in assets:
                s.add(InvPrice(asset_id=assets[code].id, price_date=today - timedelta(days=1), close=Decimal(price),
                               currency=cur, source="dev"))
        s.add(InvMarketSeries(series="USDBRL", ref_date=today - timedelta(days=1), value=Decimal("5.40")))
