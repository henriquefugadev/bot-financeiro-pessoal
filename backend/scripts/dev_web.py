"""Backend de desenvolvimento pro dashboard: SQLite com dados FICTÍCIOS e login desligado.

    backend/.venv/Scripts/python.exe backend/scripts/dev_web.py      (porta 8000)
    cd web && DEV_NO_AUTH=1 npm run dev

Só serve pra ver as telas. Recusa rodar com outro banco que não seja um SQLite local.
"""
from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "backend" / ".dev_web.sqlite"
os.environ["DATABASE_URL"] = f"sqlite:///{DB.as_posix()}"
os.environ.setdefault("APP_TIMEZONE", "America/Sao_Paulo")
os.environ["SUPABASE_URL"] = ""  # sem Storage de verdade
sys.path.insert(0, str(ROOT / "backend"))

import uvicorn  # noqa: E402

from app import db, main, web_api  # noqa: E402
from app.demo import seed_demo, seed_demo_investments  # noqa: E402
from app.rag.embeddings import HashEmbedder  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.models import FAMILY_HOUSEHOLD_ID, Base  # noqa: E402
from app.web_auth import WebUser  # noqa: E402

def seed() -> None:
    if DB.exists():
        DB.unlink()
    get_settings.cache_clear()
    factory = db.configure(get_settings().database_url)
    Base.metadata.create_all(factory.kw["bind"])
    today = date.today()
    seed_demo(factory, HashEmbedder(), today=today)  # notas, combustível e o índice do RAG (embedder falso)
    seed_demo_investments(factory, today)  # política de exemplo + cotações fictícias

if __name__ == "__main__":
    assert get_settings().database_url.startswith("sqlite"), "dev_web.py só roda com SQLite local"
    seed()
    main.app.dependency_overrides[web_api.current_user] = lambda: WebUser(
        id="dev", email="dev@local", household_id=FAMILY_HOUSEHOLD_ID, role="owner"
    )

    # SQLite de teste usa uma conexão só (StaticPool): requisições em paralelo se atropelam.
    # Em produção (Postgres + NullPool) cada requisição tem a sua conexão.
    import asyncio

    lock = asyncio.Lock()

    @main.app.middleware("http")
    async def one_at_a_time(request, call_next):
        async with lock:
            return await call_next(request)

    uvicorn.run(main.app, host="127.0.0.1", port=8000)
