# Relatório — Task 6: Tela Notas

## Objetivo
Criar componentes e página para exibição das notas fiscais no dashboard web.

## Passos executados
1. `web/components/ReceiptCard.tsx` — card de nota (loja, data, total, status válido/atenção, itens).
2. `web/components/ReceiptList.tsx` — lista com filtro por mês e query Supabase (receipts + store + receipt_items).
3. `web/app/receipts/page.tsx` — página com Navbar + ReceiptList.
4. Arquivos criados em `D:\HENRIQUE\TRABALHOS\SISTEMA FINANCEIRO PESSOAL\`.

## Design aplicado
- Flat, sem gradientes, bordas sutis.
- Status: verde (`extraction_confirmed=true`) ou âmbar (`false`).
- Filtro por mês com `<select>`.
- Grid responsivo (1 col mobile, 2 md, 3 lg).

## Próximos passos
- Verificar resposta da query `items:receipt_items(*)` se a tabela `receipt_items` não tiver relação definida no Supabase, pode exigir ajuste.
- Commit realizado (ver `git status`).
