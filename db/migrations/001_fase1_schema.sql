-- Fase 1 — schema de gastos (stores, receipts, receipt_items) + controle do bot.
-- Rodar no SQL Editor do Supabase (primeiro no projeto de dev).
-- Idempotente: pode rodar de novo sem quebrar nada.
-- Precisa andar junto com backend/app/models.py.

create table if not exists stores (
  id               uuid primary key default gen_random_uuid(),
  cnpj             varchar(14) unique,
  name             text not null,
  legal_name       text,
  normalized_name  text,
  address          text,
  city             text,
  created_at       timestamptz not null default now()
);
create index if not exists stores_normalized_name_idx on stores (normalized_name);

create table if not exists receipts (
  id                    uuid primary key default gen_random_uuid(),
  store_id              uuid references stores(id),
  purchased_at          timestamptz not null,
  total_amount          numeric(10,2) not null,
  items_sum             numeric(10,2),
  discount_amount       numeric(10,2) not null default 0,
  access_key            varchar(44) unique,          -- chave de acesso da NFC-e (evita nota duplicada)
  nfce_number           text,
  payment_method        text,
  extraction_confirmed  boolean not null default false,
  confirmation_mode     varchar(20) not null default 'auto'
                        check (confirmation_mode in ('auto', 'user_total', 'user_sum')),
  extraction_model      text,
  raw_extraction        jsonb,                        -- resposta da IA, pra debug/reprocessamento
  image_path            text,                         -- caminho no bucket privado "receipts"
  telegram_chat_id      bigint,
  created_at            timestamptz not null default now()
);
create index if not exists receipts_purchased_at_idx on receipts (purchased_at desc);
create index if not exists receipts_store_id_idx on receipts (store_id);

create table if not exists receipt_items (
  id               uuid primary key default gen_random_uuid(),
  receipt_id       uuid not null references receipts(id) on delete cascade,
  line_number      integer,
  product_name     text not null,
  normalized_name  text,                              -- base pra comparar preço entre notas (Fase 2)
  product_code     text,                              -- EAN ou código interno do mercado
  quantity         numeric(10,3) not null,
  unit             varchar(10),
  unit_price       numeric(10,4),
  total_price      numeric(10,2) not null,
  discount         numeric(10,2) not null default 0
);
create index if not exists receipt_items_receipt_id_idx on receipt_items (receipt_id);
create index if not exists receipt_items_normalized_name_idx on receipt_items (normalized_name);

-- Notas com soma divergente aguardando o clique em "Salvar"/"Descartar" no Telegram.
create table if not exists pending_receipts (
  id                uuid primary key default gen_random_uuid(),
  chat_id           bigint not null,
  extraction        jsonb not null,
  extraction_model  text,
  image_path        text,
  status            varchar(20) not null default 'pending'
                    check (status in ('pending', 'saved', 'discarded')),
  receipt_id        uuid references receipts(id) on delete set null,
  created_at        timestamptz not null default now()
);

-- update_id do Telegram já processados (o Telegram reenvia se demorarmos a responder).
create table if not exists processed_updates (
  update_id   bigint primary key,
  created_at  timestamptz not null default now()
);

-- Segurança: liga RLS sem nenhuma policy. Assim a chave pública (anon/publishable)
-- não lê nem escreve nada; só o backend (conexão Postgres / secret key) acessa.
alter table stores            enable row level security;
alter table receipts          enable row level security;
alter table receipt_items     enable row level security;
alter table pending_receipts  enable row level security;
alter table processed_updates enable row level security;

-- Bucket privado para as fotos (só existe no Supabase; ignorado em Postgres puro).
do $$
begin
  if exists (select 1 from information_schema.schemata where schema_name = 'storage') then
    insert into storage.buckets (id, name, public)
    values ('receipts', 'receipts', false)
    on conflict (id) do nothing;
  end if;
end $$;
