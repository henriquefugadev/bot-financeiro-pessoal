import uuid

import httpx
import pytest
from sqlalchemy import select

from app.households import (
    HouseholdLinkError,
    check_supabase_target,
    database_project_ref,
    describe_http_error,
    find_auth_user_id,
    link_member,
    list_members,
    supabase_project_ref,
)
from app.models import HouseholdMember

USER_1 = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER_2 = uuid.UUID("22222222-2222-2222-2222-222222222222")


def test_link_member_creates_then_updates(system_sessions, household_a):
    with system_sessions() as s:
        link_member(s, household_a, USER_1, "a@example.com", "member", 111)
        s.commit()
    with system_sessions() as s:
        link_member(s, household_a, USER_1, "novo@example.com", "owner", 222)
        s.commit()
    with system_sessions() as s:
        rows = s.scalars(select(HouseholdMember)).all()
        assert len(rows) == 1
        assert (rows[0].email, rows[0].role, rows[0].telegram_chat_id) == ("novo@example.com", "owner", 222)


def test_user_cannot_join_two_households(system_sessions, household_a, household_b):
    with system_sessions() as s:
        link_member(s, household_a, USER_1, "a@example.com", "owner", None)
        s.commit()
    with system_sessions() as s:
        with pytest.raises(HouseholdLinkError, match="outra casa"):
            link_member(s, household_b, USER_1, "a@example.com", "owner", None)


def test_link_member_validates_household_and_role(system_sessions, household_a):
    with system_sessions() as s:
        with pytest.raises(HouseholdLinkError, match="não existe"):
            link_member(s, uuid.uuid4(), USER_1, "a@example.com", "owner", None)
        with pytest.raises(HouseholdLinkError, match="role"):
            link_member(s, household_a, USER_1, "a@example.com", "admin", None)


def _client(pages):
    """Cliente httpx falso: devolve `pages[page-1]` como lista de usuários."""
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/auth/v1/admin/users"
        assert request.headers["apikey"] == "chave"
        assert request.headers["authorization"] == "Bearer chave"
        page = int(request.url.params["page"])
        users = pages[page - 1] if page <= len(pages) else []
        return httpx.Response(200, json={"users": users})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_find_auth_user_id_paginates_and_ignores_case():
    pages = [
        [{"id": str(USER_1), "email": "outro@example.com"}],
        [{"id": str(USER_2), "email": "Alvo@Example.com"}],
    ]
    found = find_auth_user_id("https://x.supabase.co", "chave", "alvo@example.com",
                              client=_client(pages), per_page=1)
    assert found == USER_2


def test_find_auth_user_id_not_found():
    with pytest.raises(HouseholdLinkError, match="não encontrado"):
        find_auth_user_id("https://x.supabase.co", "chave", "x@example.com",
                          client=_client([[{"id": str(USER_1), "email": "a@example.com"}]]), per_page=1)


def test_chat_id_already_used_by_other_user(system_sessions, household_a):
    with system_sessions() as s:
        link_member(s, household_a, USER_1, "a@example.com", "owner", 111)
        s.commit()
    with system_sessions() as s:
        with pytest.raises(HouseholdLinkError, match="chat 111"):
            link_member(s, household_a, USER_2, "b@example.com", "member", 111)
    with system_sessions() as s:  # o próprio usuário pode repetir o chat dele
        link_member(s, household_a, USER_1, "a@example.com", "owner", 111)


def test_list_members_of_household(system_sessions, household_a, household_b):
    with system_sessions() as s:
        link_member(s, household_a, USER_2, "z@example.com", "member", 222)
        link_member(s, household_a, USER_1, "a@example.com", "owner", 111)
        link_member(s, household_b, uuid.uuid4(), "outra@example.com", "owner", 333)
        s.commit()
    with system_sessions() as s:
        rows = [(m.email, m.role, m.telegram_chat_id) for m in list_members(s, household_a)]
    assert rows == [("a@example.com", "owner", 111), ("z@example.com", "member", 222)]


def test_supabase_project_ref():
    assert supabase_project_ref("https://abcdref.supabase.co") == "abcdref"
    assert supabase_project_ref("https://abcdref.supabase.co/rest/v1/") == "abcdref"
    assert supabase_project_ref("http://localhost:54321") is None
    assert supabase_project_ref("") is None


def test_database_project_ref():
    pooler = "postgresql+psycopg2://postgres.abcdref:s%40nha@aws-0-sa-east-1.pooler.supabase.com:6543/postgres"
    assert database_project_ref(pooler) == "abcdref"
    assert database_project_ref("postgresql://postgres:x@db.abcdref.supabase.co:5432/postgres") == "abcdref"
    assert database_project_ref("postgresql://postgres:x@localhost:5432/postgres") is None
    assert database_project_ref("") is None


def test_check_supabase_target():
    db_url = "postgresql://postgres.abcdref:x@aws-0-sa-east-1.pooler.supabase.com:6543/postgres"
    assert check_supabase_target("https://abcdref.supabase.co", "sb_secret_x", db_url) == "abcdref"
    with pytest.raises(HouseholdLinkError, match="projetos diferentes"):
        check_supabase_target("https://outro.supabase.co", "sb_secret_x", db_url)
    with pytest.raises(HouseholdLinkError, match="SUPABASE_URL"):
        check_supabase_target("", "sb_secret_x", db_url)
    with pytest.raises(HouseholdLinkError, match="SUPABASE_SERVICE_KEY"):
        check_supabase_target("https://abcdref.supabase.co", "", db_url)
    with pytest.raises(HouseholdLinkError, match="DATABASE_URL"):
        check_supabase_target("https://abcdref.supabase.co", "sb_secret_x", "postgresql://u:p@localhost/db")


def test_describe_http_error():
    req = httpx.Request("GET", "https://abcdref.supabase.co/auth/v1/admin/users")
    unauthorized = httpx.HTTPStatusError("401", request=req, response=httpx.Response(401, request=req))
    assert "secret key" in describe_http_error(unauthorized)
    other = httpx.HTTPStatusError("500", request=req, response=httpx.Response(500, request=req))
    assert "500" in describe_http_error(other)
    assert "rede" in describe_http_error(httpx.ConnectError("sem rede", request=req))
