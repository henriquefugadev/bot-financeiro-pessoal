-- Volta atrás da 004_casas.sql: tira household_id das tabelas e recria as unicidades globais
-- com os nomes originais (os que o Postgres gerou na 001/002).
--
-- SÓ VALE ENQUANTO O BANCO TIVER UMA CASA SÓ (a da família). Com duas casas pode haver o mesmo
-- CNPJ, chave de nota, conta etc. em casas diferentes e as unicidades globais falham; a
-- transação inteira é desfeita e nada muda. A guarda abaixo recusa antes disso.
--
-- Numa transação só. Rodar no SQL Editor do Supabase (backup antes) e voltar o deploy anterior
-- no Vercel junto: o código novo não funciona sem household_id.

begin;

do $$
begin
  if to_regclass('households') is not null and (select count(*) from households) > 1 then
    raise exception '004_down: há mais de uma casa; desfazer a 004 juntaria os dados delas';
  end if;
end $$;

-- Unicidades por casa voltam a ser globais.
alter table stores drop constraint if exists stores_household_id_cnpj_key;
alter table stores drop constraint if exists stores_cnpj_key;
alter table stores add constraint stores_cnpj_key unique (cnpj);

alter table receipts drop constraint if exists receipts_household_id_access_key_key;
alter table receipts drop constraint if exists receipts_access_key_key;
alter table receipts add constraint receipts_access_key_key unique (access_key);

alter table inv_members drop constraint if exists inv_members_household_id_telegram_chat_id_key;
alter table inv_members drop constraint if exists inv_members_telegram_chat_id_key;
alter table inv_members add constraint inv_members_telegram_chat_id_key unique (telegram_chat_id);

alter table inv_accounts drop constraint if exists inv_accounts_household_id_name_key;
alter table inv_accounts drop constraint if exists inv_accounts_name_key;
alter table inv_accounts add constraint inv_accounts_name_key unique (name);

alter table inv_goals drop constraint if exists inv_goals_household_id_code_key;
alter table inv_goals drop constraint if exists inv_goals_code_key;
alter table inv_goals add constraint inv_goals_code_key unique (code);

alter table inv_transactions drop constraint if exists inv_transactions_household_id_external_ref_key;
alter table inv_transactions drop constraint if exists inv_transactions_external_ref_key;
alter table inv_transactions add constraint inv_transactions_external_ref_key unique (external_ref);

-- inv_settings: a PK volta de (household_id, key) pra (key).
alter table inv_settings drop constraint if exists inv_settings_pkey;
alter table inv_settings add constraint inv_settings_pkey primary key (key);

-- household_id sai de todas as tabelas de casa (índice e FK vão junto com a coluna).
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
    execute 'alter table ' || quote_ident(t) || ' drop column if exists household_id';
  end loop;
end $$;

drop table if exists household_members;
drop table if exists households;

commit;
