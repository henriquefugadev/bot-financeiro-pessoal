"""Isolamento por casa: toda consulta ORM enxerga só a casa da sessão.

Os models _Parent/_Child existem só aqui. Usam o Base real (o mixin e o FK pra
`households` precisam do mesmo registry), mas as tabelas saem do
`Base.metadata` logo depois de declaradas: assim o `create_all` do conftest e o
de `scripts/dev_web.py` não as conhecem, e elas só são criadas no engine
próprio deste módulo.
"""
from __future__ import annotations

import uuid
from typing import Optional

import pytest
from sqlalchemy import ForeignKey, String, Uuid, create_engine, delete, select, update
from sqlalchemy.orm import (
    Mapped,
    make_transient_to_detached,
    mapped_column,
    relationship,
    sessionmaker,
)
from sqlalchemy.pool import StaticPool

from app import tenant
from app.models import Base, Household, ProcessedUpdate
from app.tenant import TenantMissing, TenantScoped, system_factory, tenant_factory


class _Parent(TenantScoped, Base):
    __tablename__ = "_parent"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, default="p")
    children: Mapped[list["_Child"]] = relationship(back_populates="parent")


class _Child(TenantScoped, Base):
    __tablename__ = "_child"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # FK pela coluna (e não pela string "_parent.id"): continua resolvendo depois
    # que a tabela sai do Base.metadata.
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey(_Parent.__table__.c.id))
    parent: Mapped[Optional[_Parent]] = relationship(back_populates="children")


_TEST_TABLES = [_Parent.__table__, _Child.__table__]
for _t in reversed(_TEST_TABLES):
    Base.metadata.remove(_t)


@pytest.fixture
def base():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
    )
    Household.__table__.create(engine)
    for t in _TEST_TABLES:
        t.create(engine)
    tenant.install()
    yield sessionmaker(bind=engine, expire_on_commit=False, future=True)
    engine.dispose()


@pytest.fixture
def casas(base):
    a, b = uuid.uuid4(), uuid.uuid4()
    with system_factory(base)() as s:
        s.add_all([Household(id=a, name="A"), Household(id=b, name="B")])
        s.commit()
    return a, b


@pytest.fixture
def povoado(base, casas):
    """A grava 2 parents, B grava 1. Devolve (a, b, ids de A, id de B)."""
    a, b = casas
    with tenant_factory(base, a)() as s:
        pa = [_Parent(name="a1"), _Parent(name="a2")]
        s.add_all(pa)
        s.commit()
    with tenant_factory(base, b)() as s:
        pb = _Parent(name="b1")
        s.add(pb)
        s.commit()
    return a, b, [p.id for p in pa], pb.id


def _count(session) -> int:
    return len(session.scalars(select(_Parent)).all())


def test_models_de_teste_fora_do_metadata():
    assert "_parent" not in Base.metadata.tables
    assert "_child" not in Base.metadata.tables
    assert "households" in Base.metadata.tables


def test_select_only_sees_own_household(base, povoado):
    a, b, _, _ = povoado
    with tenant_factory(base, a)() as s:
        assert _count(s) == 2
    with tenant_factory(base, b)() as s:
        assert _count(s) == 1


def test_get_by_id_of_other_household_returns_none(base, povoado):
    _, b, ids_a, id_b = povoado
    with tenant_factory(base, b)() as s:
        assert s.get(_Parent, ids_a[0]) is None
        assert s.get(_Parent, id_b) is not None


def test_lazy_load_children_is_scoped(base, povoado):
    a, b, ids_a, _ = povoado
    with system_factory(base)() as s:
        s.add_all([
            _Child(household_id=a, parent_id=ids_a[0]),
            _Child(household_id=b, parent_id=ids_a[0]),  # intruso de B
        ])
        s.commit()
    with tenant_factory(base, a)() as s:
        parent = s.get(_Parent, ids_a[0])
        assert [c.household_id for c in parent.children] == [a]
    # Parent anexado sem consulta (make_transient_to_detached): não herda opções
    # de carga, então o filtro do lazy load tem que vir do próprio evento.
    with tenant_factory(base, a)() as s:
        parent = _Parent(id=ids_a[0], household_id=a, name="a1")
        make_transient_to_detached(parent)
        s.add(parent)
        assert [c.household_id for c in parent.children] == [a]


def test_insert_fills_household(base, casas):
    a, _ = casas
    with tenant_factory(base, a)() as s:
        p = _Parent()
        s.add(p)
        s.commit()
    with system_factory(base)() as s:
        assert s.get(_Parent, p.id).household_id == a


def test_insert_for_other_household_raises(base, casas):
    a, b = casas
    with tenant_factory(base, a)() as s:
        s.add(_Parent(household_id=b))
        with pytest.raises(TenantMissing):
            s.flush()


def test_move_to_other_household_raises(base, povoado):
    a, b, ids_a, _ = povoado
    with tenant_factory(base, a)() as s:
        p = s.get(_Parent, ids_a[0])
        p.household_id = b
        with pytest.raises(TenantMissing):
            s.flush()


def test_insert_without_household_raises(base, casas):
    with base() as s:
        s.add(_Parent())
        with pytest.raises(TenantMissing):
            s.flush()
    # sessão de sistema precisa de household_id explícito
    with system_factory(base)() as s:
        s.add(_Parent())
        with pytest.raises(TenantMissing):
            s.flush()


def test_plain_session_raises(base, povoado):
    with base() as s:
        with pytest.raises(TenantMissing):
            s.execute(select(_Parent))
        with pytest.raises(TenantMissing):
            s.get(_Parent, povoado[2][0])
        with pytest.raises(TenantMissing):
            s.execute(update(_Parent).values(name="x"))
        with pytest.raises(TenantMissing):
            s.execute(delete(_Parent))


def test_plain_session_raises_on_tenant_table_in_subquery(base, povoado):
    with base() as s:
        with pytest.raises(TenantMissing):
            s.execute(
                select(Household.id).where(Household.id.in_(select(_Parent.household_id)))
            ).all()


def test_plain_session_raises_on_join_from_global_entity(base, povoado):
    with base() as s:
        with pytest.raises(TenantMissing):
            s.execute(select(Household).join(_Parent, _Parent.household_id == Household.id)).all()


def test_plain_session_raises_on_core_select(base, povoado):
    with base() as s:
        with pytest.raises(TenantMissing):
            s.execute(select(_Parent.__table__)).all()


def test_lazy_load_many_to_one_is_scoped(base, povoado):
    a, _, _, id_b = povoado
    with system_factory(base)() as s:
        c = _Child(household_id=a, parent_id=id_b)  # child de A apontando pro parent de B
        s.add(c)
        s.commit()
    with tenant_factory(base, a)() as s:
        child = s.get(_Child, c.id)
        assert child is not None
        assert child.parent is None


def test_bulk_update_and_delete_are_scoped(base, povoado):
    a, b, _, id_b = povoado
    with tenant_factory(base, a)() as s:
        s.execute(update(_Parent).values(name="x"))
        s.commit()
    with system_factory(base)() as s:
        assert s.get(_Parent, id_b).name == "b1"
    with tenant_factory(base, a)() as s:
        s.execute(delete(_Parent))
        s.commit()
    with system_factory(base)() as s:
        assert [p.id for p in s.scalars(select(_Parent))] == [id_b]


def test_system_session_sees_all(base, povoado):
    with system_factory(base)() as s:
        assert _count(s) == 3


def test_global_models_need_no_household(base):
    ProcessedUpdate.__table__.create(base.kw["bind"])
    with base() as s:
        assert s.scalars(select(ProcessedUpdate)).all() == []


def test_install_is_idempotent():
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    tenant.install()
    tenant.install()
    assert event.contains(Session, "do_orm_execute", tenant._on_execute)
    assert event.contains(Session, "before_flush", tenant._on_flush)


def test_factories_keep_bind_and_expire(base):
    hid = uuid.uuid4()
    f = tenant_factory(base, hid)
    assert f.kw["bind"] is base.kw["bind"]
    assert f.kw["expire_on_commit"] is False
    assert f.kw["info"] == {tenant.HOUSEHOLD_KEY: hid}
    assert system_factory(base).kw["info"] == {tenant.SYSTEM_KEY: True}
