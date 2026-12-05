-- Fase 4 / I1 — investimentos: política do casal, posições, cotações e sugestões de aporte.
-- Design: docs/2026-10-23-fase4-investimentos-design.md (seção 8).
-- Rodar no SQL Editor do Supabase (primeiro no projeto de dev), depois da 001.
-- Idempotente: pode rodar de novo sem quebrar nada.
-- Precisa andar junto com backend/app/models.py.
-- Percentuais guardados como fração (0 a 1). Classes: RF, ACOES_BR, FII, EXTERIOR, CRIPTO.

create table if not exists inv_members (
  id                uuid primary key default gen_random_uuid(),
  name              text not null,
  telegram_chat_id  bigint unique
);

create table if not exists inv_accounts (
  id           uuid primary key default gen_random_uuid(),
  name         text not null unique,
  institution  text,
  owner_id     uuid references inv_members(id) on delete set null,
  kind         varchar(20) not null check (kind in ('b3', 'exterior', 'cripto', 'manual'))
);

-- gasto_mensal, aporte_minimo_por_ordem etc.
create table if not exists inv_settings (
  key    text primary key,
  value  jsonb
);

create table if not exists inv_goals (
  id                       uuid primary key default gen_random_uuid(),
  code                     text not null unique,
  name                     text not null,
  kind                     varchar(20) not null check (kind in ('reserva', 'mensal', 'datada', 'longo_prazo')),
  priority                 integer not null default 99,
  target_amount            numeric(14,2),
  months_of_expenses       numeric(6,2),              -- reserva: meta = meses × gasto_mensal
  target_date              date,
  monthly_amount           numeric(14,2) check (monthly_amount > 0),          -- mensal: valor fixo por mês
  income_target_monthly    numeric(14,2) check (income_target_monthly > 0),   -- longo_prazo: renda passiva alvo
  income_yield_aa          numeric(6,4) check (income_yield_aa > 0),          -- rendimento real tirado por ano
  expected_real_return_aa  numeric(6,4) not null default 0.04,
  max_share                numeric(5,4) not null default 1 check (max_share between 0 and 1),
  active                   boolean not null default true
);

create table if not exists inv_goal_class_targets (
  goal_id     uuid not null references inv_goals(id) on delete cascade,
  class_code  varchar(20) not null check (class_code in ('RF', 'ACOES_BR', 'FII', 'EXTERIOR', 'CRIPTO')),
  target_pct  numeric(5,4) not null check (target_pct between 0 and 1),
  primary key (goal_id, class_code)
);

create table if not exists inv_assets (
  id            uuid primary key default gen_random_uuid(),
  code          text not null unique,                -- ticker (BOVA11, VOO, BTC) ou genérico (RF_VIAGEM)
  name          text,
  class_code    varchar(20) not null check (class_code in ('RF', 'ACOES_BR', 'FII', 'EXTERIOR', 'CRIPTO')),
  market        varchar(10) check (market in ('B3', 'US', 'CRYPTO')),
  currency      varchar(3) not null default 'BRL' check (currency in ('BRL', 'USD')),
  price_source  varchar(20) check (price_source in ('brapi', 'yahoo', 'mercadobitcoin')),
  fractional    boolean not null default true,
  is_generic    boolean not null default false
);

-- Posição atual: fonte da verdade (planilha da B3 + manual + "fiz assim").
-- quantity 0 = "quero começar a comprar". manual_value (na moeda do ativo) vale quando não há quantidade × cotação.
create table if not exists inv_holdings (
  id                uuid primary key default gen_random_uuid(),
  account_id        uuid not null references inv_accounts(id),
  asset_id          uuid not null references inv_assets(id),
  goal_id           uuid references inv_goals(id),
  weight            numeric(10,4) not null default 1 check (weight >= 0),
  quantity          numeric(20,8) check (quantity >= 0),
  manual_value      numeric(14,2) check (manual_value >= 0),
  value_updated_at  timestamptz,
  unique (account_id, asset_id)
);
create index if not exists inv_holdings_goal_id_idx on inv_holdings (goal_id);

create table if not exists inv_prices (
  asset_id    uuid not null references inv_assets(id) on delete cascade,
  price_date  date not null,
  close       numeric(20,8) not null check (close > 0),
  currency    varchar(3) not null check (currency in ('BRL', 'USD')),
  source      varchar(20) not null,
  fetched_at  timestamptz not null default now(),
  primary key (asset_id, price_date)
);
create index if not exists inv_prices_asset_date_idx on inv_prices (asset_id, price_date desc);

-- USDBRL (PTAX) na I1; CDI, IPCA, IBOV na I2.
create table if not exists inv_market_series (
  series      varchar(20) not null,
  ref_date    date not null,
  value       numeric(20,8) not null,
  fetched_at  timestamptz not null default now(),
  primary key (series, ref_date)
);

create table if not exists inv_suggestions (
  id               uuid primary key default gen_random_uuid(),
  reference_date   date not null,
  amount           numeric(14,2) not null check (amount > 0),
  policy_snapshot  jsonb not null,
  result           jsonb not null,
  status           varchar(20) not null default 'sugerido'
                   check (status in ('sugerido', 'executado', 'descartado')),
  chat_id          bigint,
  created_at       timestamptz not null default now(),
  decided_at       timestamptz
);

-- Planilha da B3 lida pelo bot, esperando o clique em Aplicar/Cancelar.
create table if not exists inv_imports (
  id          uuid primary key default gen_random_uuid(),
  chat_id     bigint not null,
  positions   jsonb not null,
  status      varchar(20) not null default 'pending'
              check (status in ('pending', 'applied', 'cancelled')),
  created_at  timestamptz not null default now(),
  decided_at  timestamptz
);

-- Log de movimentações (a I2 usa pra rentabilidade). Não é a fonte da posição.
create table if not exists inv_transactions (
  id            uuid primary key default gen_random_uuid(),
  account_id    uuid not null references inv_accounts(id),
  asset_id      uuid not null references inv_assets(id),
  goal_id       uuid references inv_goals(id),
  type          varchar(20) not null check (type in ('compra', 'venda', 'provento', 'ajuste')),
  quantity      numeric(20,8),
  unit_price    numeric(20,8),
  amount        numeric(14,2) not null,
  fees          numeric(14,2) not null default 0,
  currency      varchar(3) not null default 'BRL' check (currency in ('BRL', 'USD')),
  fx_rate       numeric(12,6),
  executed_at   timestamptz not null default now(),
  source        varchar(20) not null check (source in ('sugestao', 'b3', 'manual')),
  external_ref  text unique,                         -- ex: "<suggestion_id>:<ativo>" (idempotência)
  -- compra do "fiz assim" ou provento reinvestido nessa sugestão (provento sem isto = ainda não reinvestido)
  suggestion_id uuid references inv_suggestions(id)
);
create index if not exists inv_transactions_suggestion_id_idx on inv_transactions (suggestion_id);

-- Segurança: RLS ligado sem policy, igual à 001 (só o backend acessa).
alter table inv_members             enable row level security;
alter table inv_accounts            enable row level security;
alter table inv_settings            enable row level security;
alter table inv_goals               enable row level security;
alter table inv_goal_class_targets  enable row level security;
alter table inv_assets              enable row level security;
alter table inv_holdings            enable row level security;
alter table inv_prices              enable row level security;
alter table inv_market_series       enable row level security;
alter table inv_suggestions         enable row level security;
alter table inv_imports             enable row level security;
alter table inv_transactions        enable row level security;
