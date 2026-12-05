-- SaaS etapa 2 — casas (households): toda tabela com dado de cliente ganha household_id
-- e os dados que já existem vão pra casa da família (id fixo, FAMILY_HOUSEHOLD_ID em models.py).
-- Rodar no SQL Editor do Supabase depois da 003 (primeiro no staging; backup antes em produção).
-- Idempotente e numa transação só (se algo falhar, nada muda).
-- Precisa andar junto com backend/app/models.py.

begin;

create table if not exists households (
  id              uuid primary key default gen_random_uuid(),
  name            text not null,
  billing_status  text not null default 'trial'
                  check (billing_status in ('trial', 'active', 'past_due', 'canceled', 'courtesy')),
  modules         jsonb not null default '{}'::jsonb,   -- ex.: {"investments": true}
  created_at      timestamptz not null default now()
);

-- Usuário do Supabase Auth numa casa (no máximo uma casa por usuário).
create table if not exists household_members (
  id                uuid primary key default gen_random_uuid(),
  household_id      uuid not null references households(id) on delete cascade,
  user_id           uuid not null unique,
  email             text not null,
  role              text not null check (role in ('owner', 'member')),
  telegram_chat_id  bigint unique,
  created_at        timestamptz not null default now()
);
create index if not exists household_members_household_id_idx on household_members (household_id);

-- Casa da família: dona de tudo que existia antes desta migração.
insert into households (id, name, billing_status, modules)
values ('00000000-0000-0000-0000-000000000001', 'Família', 'courtesy', '{"investments": true}')
on conflict (id) do nothing;

-- household_id em toda tabela de casa (inclusive as filhas), preenchido com a família.
do $$
declare
  t text;
begin
  foreach t in array array[
    'stores', 'receipts', 'receipt_items', 'pending_receipts',
    'cash_recurring', 'cash_entries',
    'inv_members', 'inv_accounts', 'inv_settings', 'inv_goals', 'inv_goal_class_targets',
    'inv_holdings', 'inv_suggestions', 'inv_imports', 'inv_transactions'
  ] loop
    execute 'alter table ' || quote_ident(t)
         || ' add column if not exists household_id uuid references households(id) on delete cascade';
    execute 'update ' || quote_ident(t)
         || ' set household_id = ''00000000-0000-0000-0000-000000000001'' where household_id is null';
    execute 'alter table ' || quote_ident(t) || ' alter column household_id set not null';
    execute 'create index if not exists ' || quote_ident(t || '_household_id_idx')
         || ' on ' || quote_ident(t) || ' (household_id)';
  end loop;
end $$;

-- Unicidades globais viram por casa (nomes antigos = os que o Postgres gerou na 001/002).
alter table stores drop constraint if exists stores_cnpj_key;
alter table stores drop constraint if exists stores_household_id_cnpj_key;
alter table stores add constraint stores_household_id_cnpj_key unique (household_id, cnpj);

alter table receipts drop constraint if exists receipts_access_key_key;
alter table receipts drop constraint if exists receipts_household_id_access_key_key;
alter table receipts add constraint receipts_household_id_access_key_key unique (household_id, access_key);

alter table inv_members drop constraint if exists inv_members_telegram_chat_id_key;
alter table inv_members drop constraint if exists inv_members_household_id_telegram_chat_id_key;
alter table inv_members add constraint inv_members_household_id_telegram_chat_id_key
  unique (household_id, telegram_chat_id);

alter table inv_accounts drop constraint if exists inv_accounts_name_key;
alter table inv_accounts drop constraint if exists inv_accounts_household_id_name_key;
alter table inv_accounts add constraint inv_accounts_household_id_name_key unique (household_id, name);

alter table inv_goals drop constraint if exists inv_goals_code_key;
alter table inv_goals drop constraint if exists inv_goals_household_id_code_key;
alter table inv_goals add constraint inv_goals_household_id_code_key unique (household_id, code);

alter table inv_transactions drop constraint if exists inv_transactions_external_ref_key;
alter table inv_transactions drop constraint if exists inv_transactions_household_id_external_ref_key;
alter table inv_transactions add constraint inv_transactions_household_id_external_ref_key
  unique (household_id, external_ref);

-- inv_settings: a PK passa de (key) pra (household_id, key).
alter table inv_settings drop constraint if exists inv_settings_pkey;
alter table inv_settings add constraint inv_settings_pkey primary key (household_id, key);

-- Segurança: RLS ligado sem policy, igual às outras (só o backend acessa).
alter table households        enable row level security;
alter table household_members enable row level security;

-- Guarda: nenhuma unicidade global (constraint, PK ou índice único só nessa coluna) pode ter
-- sobrado com outro nome nas colunas que viraram por casa. Se sobrou, a transação é desfeita.
-- (Constraints unique/PK são índices únicos em pg_index, então pg_index cobre os três casos.)
do $$
declare
  bad text;
begin
  select string_agg(v.tbl || '(' || v.col || ') via ' || ic.relname, ', ')
    into bad
    from (values
      ('stores', 'cnpj'), ('receipts', 'access_key'), ('inv_members', 'telegram_chat_id'),
      ('inv_accounts', 'name'), ('inv_goals', 'code'), ('inv_transactions', 'external_ref'),
      ('inv_settings', 'key')
    ) as v(tbl, col)
    join pg_index i on i.indrelid = to_regclass(v.tbl) and i.indisunique and i.indnatts = 1
    join pg_attribute a on a.attrelid = i.indrelid and a.attnum = i.indkey[0] and a.attname = v.col
    join pg_class ic on ic.oid = i.indexrelid;
  if bad is not null then
    raise exception using message = '004: unicidade global ainda existe em ' || bad;
  end if;
end $$;

commit;
