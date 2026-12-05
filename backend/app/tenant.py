"""Isolamento por casa (household).

Toda tabela com dado de uma casa herda `TenantScoped`. A casa da sessão fica em
`Session.info[HOUSEHOLD_KEY]` (use `tenant_factory`); os eventos daqui:

- `do_orm_execute`: acrescenta `household_id == casa` em todo select/update/delete
  ORM, inclusive `Session.get`, lazy load de relacionamento e update/delete em
  massa. Sem casa na sessão, qualquer statement que toque tabela de casa levanta
  `TenantMissing` (falha fechada).
- `before_flush`: objeto novo sem `household_id` ganha a casa da sessão; objeto
  com outra casa (novo ou alterado) levanta `TenantMissing`.

`system_factory` (cron, backup, migrações de dado) enxerga todas as casas; lá os
inserts em tabela de casa precisam de `household_id` explícito.

Sem casa, a falha fechada olha todas as tabelas do statement (subquery, join,
`where ... in (select ...)`), não só as entidades do topo.

Não são filtrados (numa sessão com casa): SQL textual (`text(...)`) e selects Core
em `Model.__table__` (`with_loader_criteria` só age em entidades ORM). Quem usa
um dos dois filtra `household_id` na mão.
"""
from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Uuid, event, inspect
from sqlalchemy.sql.util import find_tables
from sqlalchemy.orm import (
    Mapped,
    ORMExecuteState,
    Session,
    mapped_column,
    sessionmaker,
    with_loader_criteria,
)

HOUSEHOLD_KEY = "household_id"
SYSTEM_KEY = "tenant_system"


class TenantMissing(RuntimeError):
    """Operação em tabela de casa sem casa definida (ou com a casa errada)."""


class TenantScoped:
    """Mixin declarativo: a linha pertence a uma casa."""

    household_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("households.id", ondelete="CASCADE"), nullable=False, index=True
    )


# Mappers de classes TenantScoped, registrados conforme são mapeados.
_tenant_mappers: set = set()


@event.listens_for(TenantScoped, "instrument_class", propagate=True)
def _register_tenant_mapper(mapper, class_) -> None:
    _tenant_mappers.add(mapper)


def _tenant_tables() -> set:
    return {m.local_table for m in _tenant_mappers}


def _touches_tenant(state: ORMExecuteState) -> bool:
    mappers = list(state.all_mappers)
    if state.bind_mapper is not None:
        mappers.append(state.bind_mapper)
    if any(issubclass(m.class_, TenantScoped) for m in mappers):
        return True
    # Tabelas fora do topo: subquery, join a partir de entidade global, Core.
    tables = find_tables(
        state.statement, check_columns=True, include_aliases=True, include_joins=True
    )
    tenant_tables = _tenant_tables()
    return any(t in tenant_tables for t in tables)


def _on_execute(state: ORMExecuteState) -> None:
    info = state.session.info
    if info.get(SYSTEM_KEY):
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    hid = info.get(HOUSEHOLD_KEY)
    if hid is None:
        if _touches_tenant(state):
            raise TenantMissing("sessão sem casa tocando tabela de casa")
        return
    # Vale também pra lazy load e refresh: o objeto pai pode ter nascido na própria
    # sessão (sem as opções de carga de uma consulta anterior).
    state.statement = state.statement.options(
        with_loader_criteria(
            TenantScoped, lambda cls: cls.household_id == hid, include_aliases=True
        )
    )


def _on_flush(session: Session, flush_context, instances) -> None:
    info = session.info
    system = bool(info.get(SYSTEM_KEY))
    hid = info.get(HOUSEHOLD_KEY)
    for obj in session.new:
        if not isinstance(obj, TenantScoped):
            continue
        if obj.household_id is None:
            if system or hid is None:
                raise TenantMissing(f"{type(obj).__name__} novo sem household_id")
            obj.household_id = hid
        elif not system and obj.household_id != hid:
            raise TenantMissing(f"{type(obj).__name__} novo de outra casa")
    if system:
        return
    for obj in session.dirty:
        if isinstance(obj, TenantScoped) and inspect(obj).attrs.household_id.history.has_changes():
            if obj.household_id != hid:
                raise TenantMissing(f"{type(obj).__name__} mudando de casa")


def install(session_cls: type[Session] = Session) -> None:
    """Registra os eventos uma vez só (chamar de novo não duplica)."""
    if not event.contains(session_cls, "do_orm_execute", _on_execute):
        event.listen(session_cls, "do_orm_execute", _on_execute)
    if not event.contains(session_cls, "before_flush", _on_flush):
        event.listen(session_cls, "before_flush", _on_flush)


def tenant_factory(base: sessionmaker, household_id: uuid.UUID) -> sessionmaker:
    """Sessões presas a uma casa: mesma bind do `base`, sem expirar no commit."""
    return sessionmaker(
        bind=base.kw["bind"], expire_on_commit=False, future=True,
        info={HOUSEHOLD_KEY: household_id},
    )


def system_factory(base: sessionmaker) -> sessionmaker:
    """Sessões de sistema: enxergam todas as casas."""
    return sessionmaker(
        bind=base.kw["bind"], expire_on_commit=False, future=True, info={SYSTEM_KEY: True},
    )
