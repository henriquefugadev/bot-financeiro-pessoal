-- Novo escopo (dez/2026): consumo de mercado + combustível e RAG com pgvector.
-- Rodar no SQL Editor do Supabase depois da 004 (primeiro no staging).
-- Idempotente, numa transação só e SÓ ADICIONA: nada existente é alterado ou apagado.
-- As tabelas do antigo fluxo de caixa (cash_entries, cash_recurring) ficam como estão
-- (arquivo morto); o código não lê mais. Precisa andar junto com backend/app/models.py.

begin;

-- pgvector. No Supabase a extensão mora no schema "extensions" (que já está no
-- search_path); num Postgres puro (docker de dev/testes) vai pro public.
do $$
begin
  if exists (select 1 from pg_namespace where nspname = 'extensions') then
    create extension if not exists vector with schema extensions;
  else
    create extension if not exists vector;
  end if;
end $$;

-- Categoria do item (Hortifruti, Laticínios...), lida pelo Gemini junto com a nota.
alter table receipt_items add column if not exists category text;

-- Abastecimentos: vêm da foto do cupom do posto (receipt_id preenchido) ou de uma
-- mensagem rápida no bot, tipo "abasteci 40L a 6,19" (receipt_id null).
create table if not exists fuel_fillups (
  id               uuid primary key default gen_random_uuid(),
  household_id     uuid not null references households(id) on delete cascade,
  filled_on        date not null,
  liters           numeric(8,3) not null check (liters > 0),
  price_per_liter  numeric(8,3) not null check (price_per_liter > 0),
  total            numeric(10,2) not null check (total > 0),
  store_id         uuid references stores(id) on delete set null,
  station_name     text,               -- posto digitado na mensagem (sem nota)
  fuel_type        text,               -- gasolina | etanol | diesel | gnv
  odometer_km      integer,
  receipt_id       uuid unique references receipts(id) on delete cascade,
  source           varchar(10) not null check (source in ('foto', 'texto')),
  created_at       timestamptz not null default now(),
  -- total = litros x preço, com folga de 5 centavos pro arredondamento da bomba
  constraint fuel_fillups_total_matches_check check (abs(total - liters * price_per_liter) <= 0.05)
);
create index if not exists fuel_fillups_household_id_idx on fuel_fillups (household_id);
create index if not exists fuel_fillups_filled_on_idx on fuel_fillups (household_id, filled_on);

-- RAG: um embedding por nome de produto (normalizado) de cada casa.
-- 768 dimensões = gemini-embedding-001 com outputDimensionality 768.
create table if not exists product_embeddings (
  id               uuid primary key default gen_random_uuid(),
  household_id     uuid not null references households(id) on delete cascade,
  normalized_name  text not null,
  embedding        vector(768) not null,
  model            text not null,
  updated_at       timestamptz not null default now(),
  constraint product_embeddings_household_id_normalized_name_key unique (household_id, normalized_name)
);
create index if not exists product_embeddings_household_id_idx on product_embeddings (household_id);
-- HNSW + distância de cosseno (operador <=>): busca aproximada de vizinhos.
create index if not exists product_embeddings_embedding_hnsw
  on product_embeddings using hnsw (embedding vector_cosine_ops);

-- Segurança: RLS ligado sem policy, igual às outras (só o backend acessa).
alter table fuel_fillups       enable row level security;
alter table product_embeddings enable row level security;

commit;
