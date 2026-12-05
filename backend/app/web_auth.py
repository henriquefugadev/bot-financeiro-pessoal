"""Login do dashboard web: o site manda o access token do Supabase Auth e o backend
pergunta ao próprio Supabase de quem é (funciona com chave de JWT assimétrica ou legada).
Só passa quem tem e-mail confirmado e está em `household_members`: o usuário sai daqui com
a casa dele, e é ela que o site enxerga. Resultado em cache por 1 min (por instância), pra
não chamar o Supabase a cada requisição."""
from __future__ import annotations

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.models import HouseholdMember

logger = logging.getLogger(__name__)


class AuthError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class WebUser:
    id: str
    email: str
    household_id: uuid.UUID
    role: str  # owner | member


# user_id do Supabase Auth -> (casa, papel), ou None se não é membro de nenhuma casa
MemberLookup = Callable[[str], Optional[tuple[uuid.UUID, str]]]


def household_lookup(sessions: sessionmaker) -> MemberLookup:
    """Lookup de produção: procura o membro numa sessão de sistema (`household_members` é global)."""

    def lookup(user_id: str) -> Optional[tuple[uuid.UUID, str]]:
        try:
            uid = uuid.UUID(str(user_id))
        except ValueError:
            return None
        with sessions() as s:
            row = s.execute(
                select(HouseholdMember.household_id, HouseholdMember.role).where(HouseholdMember.user_id == uid)
            ).first()
        return (row[0], row[1]) if row else None

    return lookup


class SupabaseAuth:
    TTL_S = 60  # logout ou membro tirado da casa vale em até 1 min

    def __init__(
        self,
        supabase_url: str,
        api_key: str,
        member_lookup: MemberLookup,
        client: Optional[httpx.Client] = None,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base = supabase_url.rstrip("/")
        self.key = api_key
        self.member_lookup = member_lookup
        self.client = client or httpx.Client(timeout=10.0)
        self.now = now
        self._cache: dict[str, tuple[float, WebUser]] = {}

    def verify(self, token: str) -> WebUser:
        if not token:
            raise AuthError(401, "login necessário")
        digest = hashlib.sha256(token.encode()).hexdigest()
        hit = self._cache.get(digest)
        if hit and self.now() - hit[0] < self.TTL_S:
            return hit[1]

        try:
            resp = self.client.get(
                f"{self.base}/auth/v1/user",
                headers={"apikey": self.key, "Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            logger.error("Supabase Auth fora do ar: %s", exc)
            raise AuthError(503, "não foi possível validar o login agora") from exc
        if resp.status_code != 200:
            raise AuthError(401, "sessão inválida ou expirada")

        try:
            body = resp.json()
        except ValueError as exc:
            raise AuthError(401, "sessão inválida ou expirada") from exc
        email = (body.get("email") or "").lower() if isinstance(body, dict) else ""
        # e-mail não confirmado não vale: senão quem se cadastrar com o e-mail de outro entra
        if not email or not body.get("email_confirmed_at"):
            logger.warning("login recusado: e-mail não confirmado")
            raise AuthError(403, "este usuário não tem acesso")
        user_id = str(body.get("id"))
        try:
            member = self.member_lookup(user_id)
        except Exception as exc:  # noqa: BLE001 — banco fora não pode virar 500 nem acesso vazio
            logger.error("não consegui procurar a casa do usuário: %s", exc)
            raise AuthError(503, "não foi possível validar o login agora") from exc
        if member is None:
            logger.warning("login recusado: usuário sem casa")
            raise AuthError(403, "sua conta ainda não está ligada a uma casa")
        household_id, role = member
        user = WebUser(id=user_id, email=email, household_id=household_id, role=role)
        if len(self._cache) > 256:
            self._cache.clear()
        self._cache[digest] = (self.now(), user)
        return user
