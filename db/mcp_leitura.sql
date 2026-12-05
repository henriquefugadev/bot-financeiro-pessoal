-- Usuário SÓ LEITURA para o servidor MCP (backend/mcp_server). Rodar no SQL Editor do Supabase
-- depois da 005, trocando a senha. Idempotente.
--
-- Duas travas no próprio banco, independentes do código:
--   1. GRANT só de SELECT, e só no que as ferramentas leem (consumo + carteira/política).
--      Escrever dá erro; transações, sugestões salvas e membros nem são legíveis.
--   2. RLS: as tabelas já têm RLS ligado sem policy (ninguém além do dono lê). As policies abaixo
--      deixam este usuário ler SÓ as linhas da casa da família.
--
-- Conexão pelo pooler do Supabase: usuário "mcp_leitura.<ref-do-projeto>", porta 6543.

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'mcp_leitura') then
    create role mcp_leitura login password 'TROQUE-ESTA-SENHA';
  end if;
end $$;

grant usage on schema public to mcp_leitura;
do $$
begin
  if exists (select 1 from pg_namespace where nspname = 'extensions') then
    execute 'grant usage on schema extensions to mcp_leitura';  -- tipo vector e operador <=>
  end if;
end $$;

grant select on stores, receipts, receipt_items, fuel_fillups, product_embeddings,
  inv_accounts, inv_settings, inv_goals, inv_goal_class_targets, inv_holdings,
  inv_assets, inv_prices, inv_market_series to mcp_leitura;

-- casa da família (FAMILY_HOUSEHOLD_ID em backend/app/models.py)
do $$
declare
  t text;
begin
  foreach t in array array['stores', 'receipts', 'receipt_items', 'fuel_fillups', 'product_embeddings',
                           'inv_accounts', 'inv_settings', 'inv_goals', 'inv_goal_class_targets',
                           'inv_holdings'] loop
    execute format('drop policy if exists mcp_leitura_casa on %I', t);
    execute format(
      'create policy mcp_leitura_casa on %I for select to mcp_leitura '
      'using (household_id = ''00000000-0000-0000-0000-000000000001'')', t);
  end loop;
  -- cadastro de ativos e cotações são globais (sem household_id)
  foreach t in array array['inv_assets', 'inv_prices', 'inv_market_series'] loop
    execute format('drop policy if exists mcp_leitura_global on %I', t);
    execute format('create policy mcp_leitura_global on %I for select to mcp_leitura using (true)', t);
  end loop;
end $$;
