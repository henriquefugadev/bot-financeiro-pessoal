"""Vincula um login do Supabase Auth a uma casa (e ao chat do Telegram dele).

Uso (na raiz do repositório, com DATABASE_URL, SUPABASE_URL e SUPABASE_SERVICE_KEY no .env):
    python backend/scripts/vincular_membro.py --email x@y.com --role owner --chat-id 123
    python backend/scripts/vincular_membro.py --email x@y.com --role member --household <uuid>

Idempotente: rodar de novo atualiza e-mail, papel e chat_id. A casa padrão é a da família.
Recusa rodar se DATABASE_URL e SUPABASE_URL forem de projetos Supabase diferentes.
"""
from __future__ import annotations

import argparse
import sys
import uuid

import _path  # noqa: F401
import httpx

from app.config import get_settings
from app.db import get_session_factory, session_scope
from app.households import (
    HouseholdLinkError,
    check_supabase_target,
    describe_http_error,
    find_auth_user_id,
    link_member,
    list_members,
)
from app.models import FAMILY_HOUSEHOLD_ID
from app.tenant import system_factory


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Vincula um usuário a uma casa.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--role", required=True, choices=["owner", "member"])
    parser.add_argument("--chat-id", type=int, default=None, help="chat_id do Telegram")
    parser.add_argument("--household", type=uuid.UUID, default=FAMILY_HOUSEHOLD_ID,
                        help="casa (padrão: a da família)")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("DATABASE_URL não configurada no .env")
        return 1
    try:
        ref = check_supabase_target(settings.supabase_url, settings.supabase_service_key, settings.database_url)
        print(f"Projeto Supabase: {ref} (banco e Auth)")
        user_id = find_auth_user_id(settings.supabase_url, settings.supabase_service_key, args.email)
        sessions = system_factory(get_session_factory(settings.database_url))
        with session_scope(sessions) as session:
            member = link_member(session, args.household, user_id, args.email, args.role, args.chat_id)
            print(f"Vinculado: {member.email} -> casa {member.household_id} "
                  f"({member.role}, chat {member.telegram_chat_id})")
        with session_scope(sessions) as session:
            print(f"Membros da casa {args.household}:")
            for m in list_members(session, args.household):
                print(f"  {m.email}  {m.role}  chat {m.telegram_chat_id}")
    except HouseholdLinkError as exc:
        print(f"Erro: {exc}")
        return 1
    except httpx.HTTPError as exc:
        print(f"Erro: {describe_http_error(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
