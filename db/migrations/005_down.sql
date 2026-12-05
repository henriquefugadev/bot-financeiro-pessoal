-- Desfaz a 005 (só se for preciso voltar o deploy). APAGA os abastecimentos e os embeddings:
-- rode backup.py antes. Os embeddings se refazem com scripts/reindexar_produtos.py.
-- Rodar antes da 004_down.sql, se as duas forem desfeitas.
begin;
drop table if exists product_embeddings;
drop table if exists fuel_fillups;
alter table receipt_items drop column if exists category;
commit;
