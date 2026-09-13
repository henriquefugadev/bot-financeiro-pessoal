# Task 5 Report — Gráficos (ExpenseChart + CategoryBarChart)

## Status: Completo

## Arquivos criados
- `web/components/ExpenseChart.tsx` — LineChart mensal (azul accent)
- `web/components/CategoryBarChart.tsx` — BarChart por categoria (verde positive)

## Arquivos modificados
- `web/app/page.tsx` — importa os dois componentes e renderiza abaixo do ExpenseCard com dados derivados (últimos valores do próprio Supabase + placeholders para histórico)

## Decisões de design
- Cor da linha: `#3B82F6` (var --accent) — gasto como neutro, não como "erro"
- Cor da barra: `#10B981` (var --positive) — verde para categoria, reforçando leitura de magnitude
- Tooltip com `boxShadow` leve e `borderRadius 8px` para combinar com cantos sutis do design system
- `YAxis` com `tickFormatter` em R$ para legibilidade direta sem depender de tooltip
- `ResponsiveContainer` 100% para mobile-first (240px altura, suficiente sem scroll excessivo)

## Commit
- `46415cb` — feat(dashboard): add ExpenseChart and CategoryBarChart components

## Próxima task
Task 6: ReceiptCard + ReceiptList (tela `/receipts`)
