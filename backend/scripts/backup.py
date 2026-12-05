"""Backup completo: banco (pg_dump) + fotos do Storage + manifesto de conferência.

Uso (com BACKUP_DATABASE_URL no .env, apontando pro Session pooler, porta 5432;
o Transaction pooler, 6543, não serve pra pg_dump):
    python backend/scripts/backup.py [--out D:/BACKUPS/financeiro] [--pg-image postgres:17]

Gera <out>/<AAAA-MM-DD_HHMM>/{db.dump, storage/..., manifest.json}.
O repositório tem remoto público: o script recusa qualquer --out dentro dele.
Depois confira com: python backend/scripts/backup_verify.py <pasta-do-backup>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import _path  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.backup_manifest import build_manifest, list_storage_objects
from app.config import get_settings
from app.services.storage import ReceiptStorage
from app.tenant import system_factory

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = "D:/BACKUPS/financeiro"


def inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(ROOT.resolve())
        return True
    except ValueError:
        return False


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--pg-image", default="postgres:17", help="imagem com pg_dump >= versão do servidor")
    args = parser.parse_args()

    out_root = Path(args.out)
    if inside_repo(out_root):
        print(f"ERRO: --out ({out_root}) está dentro do repositório, que tem remoto público.", file=sys.stderr)
        return 2
    url = os.environ.get("BACKUP_DATABASE_URL", "").strip()
    if not url:
        print("ERRO: defina BACKUP_DATABASE_URL no .env (Session pooler, porta 5432).", file=sys.stderr)
        return 2
    if ":6543" in url:
        print("ERRO: a porta 6543 é o Transaction pooler; pg_dump precisa do Session pooler (5432).", file=sys.stderr)
        return 2

    dest = out_root / datetime.now().strftime("%Y-%m-%d_%H%M")
    dest.mkdir(parents=True, exist_ok=False)
    print(f"Backup em {dest}")

    # pg_dump (libpq) não entende o prefixo do driver SQLAlchemy
    pg_url = url.replace("postgresql+psycopg://", "postgresql://").replace("postgres://", "postgresql://")
    print("1/3 pg_dump...")
    with open(dest / "db.dump", "wb") as fh:
        proc = subprocess.run(
            ["docker", "run", "--rm", args.pg_image, "pg_dump", "--format=custom", "--no-owner",
             "--schema=public", pg_url],
            stdout=fh,
        )
    if proc.returncode != 0:
        print("ERRO: pg_dump falhou (se o servidor for mais novo que o cliente, use --pg-image).", file=sys.stderr)
        return 1

    print("2/3 Storage...")
    settings = get_settings()
    storage = ReceiptStorage(settings.supabase_url, settings.supabase_service_key, settings.storage_bucket)
    objects = list_storage_objects(storage)
    base = f"{storage.base}/storage/v1/object/{storage.bucket}"
    for i, path in enumerate(objects, 1):
        resp = storage.client.get(f"{base}/{quote(path)}", headers=storage._headers())
        resp.raise_for_status()
        target = dest / "storage" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(resp.content)
        if i % 50 == 0:
            print(f"   {i}/{len(objects)}")

    print("3/3 manifesto...")
    sa_url = url if "+" in url.split("://", 1)[0] else "postgresql+psycopg://" + pg_url.split("://", 1)[1]
    engine = create_engine(sa_url)
    # sessão de sistema: o manifesto conta as linhas de todas as casas
    with system_factory(sessionmaker(bind=engine))() as session:
        manifest = build_manifest(session)
    manifest["storage_objects"] = len(objects)
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"OK: {sum(manifest['tables'].values())} linhas em {len(manifest['tables'])} tabelas, "
          f"{len(objects)} arquivos no Storage, {manifest['receipt_images']} notas com foto.")
    if manifest["absent_tables"]:
        print(f"(tabelas que ainda não existem neste banco: {', '.join(manifest['absent_tables'])})")
    print(f'Agora rode: python backend/scripts/backup_verify.py "{dest}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
