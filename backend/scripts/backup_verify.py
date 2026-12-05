"""Verifica um backup restaurando o dump num Postgres temporário (Docker, porta 55432).

Uso: python backend/scripts/backup_verify.py <pasta-do-backup> [--pg-image postgres:17]
Sai com 0 e "BACKUP OK" quando manifesto, Storage e imagens batem; senão lista as diferenças e sai com 1.
Erros conhecidos do pg_restore (papéis/extensões do Supabase ausentes no Postgres puro) viram aviso;
qualquer outro erro reprova. Precisa do Docker Desktop instalado e rodando.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import _path  # noqa: F401
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.backup_manifest import build_manifest, classify_restore_stderr, diff_manifests
from app.models import Receipt
from app.tenant import system_factory

CONTAINER = "financeiro-backup-verify"
PORT = 55432
URL = f"postgresql+psycopg://postgres:verify@localhost:{PORT}/postgres"


def _docker(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], **kw)


def check_storage(folder: Path, manifest: dict, image_paths: list[str]) -> list[str]:
    problems: list[str] = []
    storage_dir = folder / "storage"
    files = (
        {p.relative_to(storage_dir).as_posix() for p in storage_dir.rglob("*") if p.is_file()}
        if storage_dir.exists()
        else set()
    )
    expected = manifest.get("storage_objects")
    if expected is not None and len(files) != expected:
        problems.append(f"storage: manifesto diz {expected} arquivos, pasta tem {len(files)}")
    for path in image_paths:
        if path not in files:
            problems.append(f"imagem ausente no backup: {path}")
    return problems


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder")
    parser.add_argument("--pg-image", default="postgres:17")
    args = parser.parse_args()
    folder = Path(args.folder).resolve()
    dump, manifest_file = folder / "db.dump", folder / "manifest.json"
    if not dump.exists() or not manifest_file.exists():
        print(f"ERRO: {folder} não tem db.dump e manifest.json.", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

    _docker("rm", "-f", CONTAINER, capture_output=True)
    problems: list[str] = []
    try:
        started = _docker("run", "-d", "--name", CONTAINER, "-e", "POSTGRES_PASSWORD=verify",
                          "-p", f"{PORT}:5432", args.pg_image, capture_output=True)
        if started.returncode != 0:
            print("ERRO: não consegui subir o Postgres temporário (o Docker está rodando?).", file=sys.stderr)
            return 2
        for _ in range(60):
            if _docker("exec", CONTAINER, "pg_isready", "-U", "postgres", capture_output=True).returncode == 0:
                break
            time.sleep(1)
        time.sleep(2)  # o pg_isready responde antes do init terminar de reiniciar o servidor
        _docker("cp", str(dump), f"{CONTAINER}:/tmp/db.dump", check=True)
        restore = _docker("exec", CONTAINER, "pg_restore", "--no-owner", "--no-privileges",
                          "-U", "postgres", "-d", "postgres", "/tmp/db.dump", capture_output=True, text=True)
        if restore.returncode != 0:
            print("pg_restore saiu com erro; saída:")
            print(restore.stderr.strip())
            benign, serious = classify_restore_stderr(restore.stderr)
            if serious:
                problems += [f"pg_restore: {line}" for line in serious]
            else:
                # papéis/extensões do Supabase que não existem aqui: quem decide é o manifesto
                print(f"AVISO: {len(benign)} erro(s) conhecido(s) e inofensivo(s) do pg_restore; "
                      "seguindo para a conferência do manifesto.")

        engine = create_engine(URL)
        # sessão de sistema: o manifesto conta as linhas de todas as casas
        with system_factory(sessionmaker(bind=engine))() as session:
            restored = build_manifest(session)
            image_paths = list(
                session.execute(select(Receipt.image_path).where(Receipt.image_path.is_not(None))).scalars()
            )
        problems += diff_manifests(manifest, restored)
        problems += check_storage(folder, manifest, image_paths)
    finally:
        _docker("rm", "-f", CONTAINER, capture_output=True)

    if problems:
        print("BACKUP COM PROBLEMAS:")
        for p in problems:
            print(f" - {p}")
        return 1
    print("BACKUP OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
