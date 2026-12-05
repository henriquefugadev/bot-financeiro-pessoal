-- Fase 3 — dashboard web: fluxo de caixa (entradas, saídas sem nota, gastos fixos)
-- e categoria nas notas. Design: docs/2026-10-25-fase3-dashboard-design.md (seção 6).
-- Rodar no SQL Editor do Supabase depois da 002. Idempotente.
-- Precisa andar junto com backend/app/models.py.

create table if not exists cash_recurring (
  id            uuid primary key default gen_random_uuid(),
  kind          varchar(10) not null check (kind in ('entrada', 'saida')),
  category      text not null,
  description   text,
  amount        numeric(12,2) not null check (amount > 0),
  day_of_month  integer not null default 1 check (day_of_month between 1 and 28),
  start_month   date not null,              -- 1º dia do primeiro mês
  end_month     date,                       -- 1º dia do último mês (null = sem fim)
  active        boolean not null default true,
  created_at    timestamptz not null default now()
);

create table if not exists cash_entries (
  id            uuid primary key default gen_random_uuid(),
  kind          varchar(10) not null check (kind in ('entrada', 'saida')),
  category      text not null,
  description   text,
  amount        numeric(12,2) not null check (amount > 0),
  occurred_on   date not null,
  recurring_id  uuid references cash_recurring(id) on delete set null,
  ref_month     date,                       -- só nos gerados por um fixo
  source        varchar(10) not null default 'site' check (source in ('site', 'bot', 'fixo')),
  created_by    text,
  deleted_at    timestamptz,                -- gerado por fixo e excluído (não gerar de novo)
  created_at    timestamptz not null default now(),
  unique (recurring_id, ref_month)
);
create index if not exists cash_entries_occurred_on_idx on cash_entries (occurred_on);

alter table receipts add column if not exists category text not null default 'Mercado';
alter table pending_receipts alter column chat_id drop not null;

-- Segurança: RLS ligado sem policy, igual às outras (só o backend acessa).
alter table cash_recurring enable row level security;
alter table cash_entries   enable row level security;
