import uuid

import httpx
import pytest

from app.web_auth import AuthError, SupabaseAuth

CASA_A = uuid.UUID("00000000-0000-0000-0000-0000000000a1")


def make(handler, lookup=lambda user_id: (CASA_A, "owner"), now=lambda: 0.0):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    auth = SupabaseAuth("https://x.supabase.co", "sb_secret_test", lookup, client=client, now=now)
    return auth, calls


def ok_user(email="ana@ex.com"):
    return lambda request: httpx.Response(
        200, json={"id": "u1", "email": email, "email_confirmed_at": "2026-10-25T10:00:00Z"}
    )


def test_valid_token_returns_user():
    auth, calls = make(ok_user())
    user = auth.verify("tok")
    assert user.email == "ana@ex.com"
    req = calls[0]
    assert str(req.url) == "https://x.supabase.co/auth/v1/user"
    assert req.headers["authorization"] == "Bearer tok"
    assert req.headers["apikey"] == "sb_secret_test"


def test_email_is_case_insensitive():
    auth, _ = make(ok_user("Ana@Ex.com"))
    assert auth.verify("tok").email == "ana@ex.com"


def test_missing_or_invalid_token():
    auth, _ = make(lambda r: httpx.Response(401, json={"msg": "bad jwt"}))
    with pytest.raises(AuthError) as e:
        auth.verify("")
    assert e.value.status == 401
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status == 401


def test_member_gets_household():
    seen = []

    def lookup(user_id):
        seen.append(user_id)
        return (CASA_A, "owner")

    auth, _ = make(ok_user(), lookup=lookup)
    user = auth.verify("tok")
    assert user.household_id == CASA_A and user.role == "owner" and user.id == "u1"
    assert seen == ["u1"]


def test_confirmed_user_without_household_is_403():
    auth, _ = make(ok_user("intruso@ex.com"), lookup=lambda user_id: None)
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status == 403
    assert e.value.detail == "sua conta ainda não está ligada a uma casa"


def test_unconfirmed_email_still_401_or_403():
    looked = []
    auth, _ = make(
        lambda r: httpx.Response(200, json={"id": "u1", "email": "ana@ex.com", "email_confirmed_at": None}),
        lookup=lambda user_id: looked.append(user_id) or (CASA_A, "owner"),
    )
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status in (401, 403)
    assert looked == []  # nem chega a procurar a casa


def test_member_lookup_failure_is_503():
    def boom(user_id):
        raise RuntimeError("banco fora")

    auth, _ = make(ok_user(), lookup=boom)
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status == 503


def test_cache_until_ttl():
    clock = [0.0]
    auth, calls = make(ok_user(), now=lambda: clock[0])
    auth.verify("tok")
    auth.verify("tok")
    assert len(calls) == 1
    clock[0] = SupabaseAuth.TTL_S + 1
    auth.verify("tok")
    assert len(calls) == 2


def test_network_error_is_503():
    def boom(request):
        raise httpx.ConnectError("fora")

    auth, _ = make(boom)
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status == 503


def test_non_json_body_is_401():
    auth, _ = make(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(AuthError) as e:
        auth.verify("tok")
    assert e.value.status == 401
