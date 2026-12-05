"""Vínculo de usuários (Supabase Auth) a casas. Usado pelo script vincular_membro.py."""
from __future__ import annotations

import re
import uuid
from typing import Optional
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models import Household, HouseholdMember

ROLES = ("owner", "member")


class HouseholdLinkError(ValueError):
    """Pedido de vínculo inválido (mensagem pensada para quem roda o script)."""


def link_member(
    session: Session,
    household_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str,
    role: str,
    telegram_chat_id: Optional[int],
) -> HouseholdMember:
    """Vincula o usuário à casa. Idempotente: repetir atualiza e-mail, papel e chat_id.

    Use uma sessão de sistema (household_members é tabela global). Não dá commit.
    """
    if role not in ROLES:
        raise HouseholdLinkError(f"role inválido: {role!r} (use 'owner' ou 'member')")
    if session.get(Household, household_id) is None:
        raise HouseholdLinkError(f"A casa {household_id} não existe")

    member = session.scalars(select(HouseholdMember).where(HouseholdMember.user_id == user_id)).first()
    if member is not None and member.household_id != household_id:
        raise HouseholdLinkError(
            f"O usuário {email} já pertence a outra casa ({member.household_id}); "
            "cada usuário só pode estar em uma casa"
        )
    if telegram_chat_id is not None:
        other = session.scalars(
            select(HouseholdMember).where(
                HouseholdMember.telegram_chat_id == telegram_chat_id, HouseholdMember.user_id != user_id
            )
        ).first()
        if other is not None:
            raise HouseholdLinkError(
                f"O chat {telegram_chat_id} do Telegram já está vinculado a {other.email}; "
                "confira o --chat-id (cada pessoa tem o seu)"
            )
    if member is None:
        member = HouseholdMember(household_id=household_id, user_id=user_id)
        session.add(member)
    member.email = email
    member.role = role
    member.telegram_chat_id = telegram_chat_id
    session.flush()
    return member


def list_members(session: Session, household_id: uuid.UUID) -> list[HouseholdMember]:
    """Membros da casa, por e-mail (sessão de sistema)."""
    return list(
        session.scalars(
            select(HouseholdMember)
            .where(HouseholdMember.household_id == household_id)
            .order_by(HouseholdMember.email)
        )
    )


_SUPABASE_HOST = re.compile(r"^([a-z0-9]+)\.supabase\.co$")
_DB_HOST = re.compile(r"^db\.([a-z0-9]+)\.supabase\.co$")


def supabase_project_ref(supabase_url: str) -> Optional[str]:
    """Ref do projeto em `https://<ref>.supabase.co` (None se não for uma URL do Supabase)."""
    host = (urlsplit(supabase_url.strip()).hostname or "") if supabase_url else ""
    match = _SUPABASE_HOST.match(host)
    return match.group(1) if match else None


def database_project_ref(database_url: str) -> Optional[str]:
    """Ref do projeto na DATABASE_URL: usuário `postgres.<ref>` (pooler) ou host `db.<ref>.supabase.co`."""
    if not database_url or not database_url.strip():
        return None
    try:
        url = make_url(database_url.strip())
    except Exception:  # URL malformada: não dá pra identificar o projeto
        return None
    user, host = url.username or "", url.host or ""
    if user.startswith("postgres.") and len(user) > len("postgres."):
        return user[len("postgres."):]
    match = _DB_HOST.match(host)
    return match.group(1) if match else None


def check_supabase_target(supabase_url: str, service_key: str, database_url: str) -> str:
    """Confere que banco e Auth são o mesmo projeto Supabase e devolve o ref dele.

    Evita vincular um usuário do Auth de produção num banco de staging (ou o contrário).
    """
    if not supabase_url or not supabase_url.strip():
        raise HouseholdLinkError("SUPABASE_URL não configurada no .env")
    if not service_key or not service_key.strip():
        raise HouseholdLinkError("SUPABASE_SERVICE_KEY não configurada no .env (use a secret key)")
    auth_ref = supabase_project_ref(supabase_url)
    if auth_ref is None:
        raise HouseholdLinkError("SUPABASE_URL não parece ser de um projeto Supabase (<ref>.supabase.co)")
    db_ref = database_project_ref(database_url)
    if db_ref is None:
        raise HouseholdLinkError(
            "Não consegui identificar o projeto Supabase na DATABASE_URL "
            "(esperado usuário postgres.<ref> ou host db.<ref>.supabase.co)"
        )
    if db_ref != auth_ref:
        raise HouseholdLinkError(
            f"DATABASE_URL ({db_ref}) e SUPABASE_URL ({auth_ref}) apontam para projetos diferentes; "
            "o banco e o Auth precisam ser do mesmo projeto"
        )
    return auth_ref


def describe_http_error(exc: httpx.HTTPError) -> str:
    """Mensagem amigável para falha ao falar com a Admin API do Supabase Auth."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (401, 403):
            return f"chave do Supabase inválida (HTTP {status}) — use a secret key (sb_secret_...)"
        return f"o Supabase Auth respondeu HTTP {status}"
    return f"falha de rede ao falar com o Supabase: {exc}"


def find_auth_user_id(
    supabase_url: str,
    service_key: str,
    email: str,
    client: Optional[httpx.Client] = None,
    per_page: int = 200,
) -> uuid.UUID:
    """Procura o id do usuário no Supabase Auth pelo e-mail (Admin API, paginada)."""
    own_client = client is None
    http = client or httpx.Client(timeout=15)
    headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}
    wanted = email.strip().lower()
    try:
        page = 1
        while True:
            resp = http.get(
                f"{supabase_url.rstrip('/')}/auth/v1/admin/users",
                headers=headers,
                params={"page": page, "per_page": per_page},
            )
            resp.raise_for_status()
            users = resp.json().get("users", [])
            for user in users:
                if (user.get("email") or "").lower() == wanted:
                    return uuid.UUID(user["id"])
            if len(users) < per_page:
                break
            page += 1
    finally:
        if own_client:
            http.close()
    raise HouseholdLinkError(f"Usuário {email} não encontrado no Supabase Auth")
