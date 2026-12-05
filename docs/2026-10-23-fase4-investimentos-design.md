# Fase 4 — Investimentos: "onde aportar" (design)

Data: 2026-10-23 · Status: aprovado para implementação (motor já implementado)
Plano de execução: [`2026-10-23-fase4-investimentos-plan.md`](2026-10-23-fase4-investimentos-plan.md)

> Este documento vai pro git, e o repositório tem remoto público. **Nada de número real aqui.** Gastos, metas, valores e posições do casal ficam só em `politica.yaml` (fora do git) e no projeto do Claude.

## 1. Objetivo

Todo mês o casal aporta um valor. O sistema responde **"onde coloco esse dinheiro?"** com base
na política que o próprio casal escreveu: objetivos, prioridades, metas por classe e peso de cada
ativo. Também mostra o progresso de cada objetivo: reserva, viagens, bens, renda passiva.

## 2. Decisões tomadas (conversa de 23/10/2026)

| Tema | Decisão |
|---|---|
| Família | **Carteira única do casal.** Os dois usam o bot (os dois `chat_id` em `ALLOWED_CHAT_IDS`). O banco guarda o titular de cada conta (útil pra IR no futuro). |
| Método | **Metas por objetivo + alocação-alvo.** Nada de ranking por indicador nem IA escolhendo ativo. |
| Objetivos | Reserva de emergência → viagens (valor fixo por mês) → bem com data → **renda passiva** (objetivo principal, de longo prazo). |
| Custódia | Tudo no Inter: ações, FIIs, ETFs, Tesouro e CDBs aparecem na B3; ações americanas (Inter Global) e bitcoin não aparecem. |
| Entrada de dados | **Planilha de posição da B3 + ajuste manual** pro que não aparece nela. |
| Interface | Telegram primeiro (`/aporte 1500`), dashboard depois (I3). |
| Onde construir | Desenho no Cowork; implementação no Claude Code seguindo o plano. |

## 3. Princípio: a política é do casal, a conta é do sistema

O CLAUDE.md proíbe recomendação de compra. A Fase 4 continua respeitando isso:

- **O casal escreve a política** (`politica.yaml` → banco): objetivos, prioridades, metas por classe, ativos e pesos.
- **O motor é determinístico** (`backend/app/invest/engine.py`): calcula qual parte da carteira está mais longe da política e manda o dinheiro novo pra lá. Mesma entrada, mesma saída, testável.
- **Toda sugestão mostra o porquê**: % atual vs meta de cada classe, quanto falta em cada objetivo.
- **Nenhum LLM escolhe ativo.** O chat de IA (Fase 2/5) pode explicar uma sugestão, nunca inventar uma fora da política.
- **Nunca vende e nunca executa ordem.** O casal compra na corretora; o sistema só registra.

## 4. Conceitos

- **Objetivo (pote)**: um destino para o dinheiro, com tipo e prioridade.
  - `reserva`: meta = N meses de gasto do casal, com liquidez diária. Leva até X% do aporte enquanto incompleta.
  - `mensal`: valor fixo por mês (ex: viagens). Meta de valor opcional.
  - `datada`: valor + data (bem, viagem grande). Renda fixa que vença antes da data.
  - `longo_prazo`: recebe o que sobra e tem metas por classe. Só existe um. Meta opcional de **renda passiva**: patrimônio-alvo = renda mensal × 12 ÷ rendimento real que dá pra tirar por ano.
- **Classe**: `RF`, `ACOES_BR` (inclui BOVA11), `FII`, `EXTERIOR`, `CRIPTO`.
- **Ativo**: ticker real (ITUB4, BOVA11, BTC…) ou **genérico** sem cotação (`RF_VIAGEM`, `TESOURO_IPCA`). Genérico vira sugestão em R$ e o casal escolhe o título na hora.
- **Posição**: quanto existe hoje de cada ativo, dentro de um objetivo. Cada (conta, ativo) pertence a **um** objetivo; se o mesmo título servir a dois objetivos, cadastre dois códigos.

## 5. Motor de aporte (implementado)

Entrada: valor do aporte, objetivos com posições e cotações, data de referência e ordem mínima.

**Passo 1, divisão entre objetivos** (por prioridade):

1. `reserva`: recebe o que falta, limitado a `max_percentual_do_aporte`.
2. `mensal`: recebe o valor fixo.
3. `datada`: recebe o **aporte mensal necessário** pra chegar no valor na data, considerando o rendimento real esperado (fórmula de anuidade). Se não couber, recebe o que der e fica marcada **"meta em risco"**.
4. `longo_prazo`: recebe o resto.

**Proventos são reinvestidos fora da fila.** Rendimentos de FII, dividendos e JCP voltam direto pro objetivo de `reinvestir_proventos_em` (padrão: o de longo prazo), mesmo enquanto a reserva leva todo o dinheiro novo. A bola de neve da renda passiva não para durante a reserva, e o casal vive só do salário menos o aporte. Renda fixa e Tesouro já reinvestem sozinhos.

Se uma reserva incompleta leva o aporte inteiro (100%), os objetivos seguintes ficam **"aguardando a reserva"** em vez de "em risco". A `datada` mostra quanto vai precisar por mês depois que a reserva completar (meses até a data menos meses até a reserva).

**Passo 2, dentro do objetivo: enchimento até a meta, sem vender.** Calcula o valor ideal de cada classe depois do aporte (`meta% × (total atual + aporte)`) e o déficit de cada uma. O dinheiro vai pro maior déficit até ele empatar com o segundo maior, depois sobe os dois juntos, e assim por diante. É a divisão que deixa a carteira mais perto da meta sem vender nada. Classe acima da meta não recebe. O mesmo algoritmo divide a classe entre os ativos, pelos pesos.

**Passo 3, ordens executáveis.**
- Fatias abaixo de `aporte_minimo_por_ordem` (padrão R$ 50) são cortadas e redistribuídas. Isso concentra o aporte em poucas ordens.
- Ação BR e FII viram **quantidade inteira**. O troco primeiro completa mais uma cota (a que mais ficou faltando), depois vai pro maior ativo fracionável ou sem cotação do mesmo objetivo (Tesouro, BTC, ação americana). Se não couber em nada, volta como **sobra** pro próximo mês.
- Garantia testada: soma das ordens + sobra = aporte, ao centavo.

**Exemplos** (rodados com `politica.example.yaml`, números fictícios):

```
Aporte de R$ 1.500,00

1. Reserva de emergência — R$ 1.050,00
   faltam R$ 36.000,00 (0% da meta de R$ 36.000,00); nesse ritmo, ~35 meses
2. Viagens — R$ 300,00
   valor fixo de R$ 300,00/mês
3. Entrada do imóvel — R$ 150,00
   ⚠ precisa de R$ 1.084,36/mês pra bater R$ 60.000,00 na data — meta em risco
4. Independência financeira — R$ 0,00
   patrimônio R$ 8.872,40 de R$ 960.000,00 (1%)
   renda que isso já pagaria: ~R$ 36,97/mês de R$ 4.000,00/mês
```

O primeiro valor do sistema é deixar visível quando o aporte não fecha todos os objetivos ao mesmo tempo. A escolha entre aumentar o aporte, adiar uma data ou baixar uma meta é do casal.

Com reserva e metas completas, o longo prazo recebe tudo e vai pras classes mais atrasadas:

```
1. Independência financeira — R$ 1.500,00
   classe: agora → depois (meta)
   Exterior: 9% → 17% (20%)  + R$ 1.126,37
   Renda fixa: 32% → 32% (35%)  + R$ 373,63
   Ações BR: 35% → 31% (25%)
   • ETF_EUA: 0,38627229 × R$ 2.916,00 = R$ 1.126,37
   • TESOURO_IPCA: R$ 373,63
```

## 6. Como pensar a alocação de renda passiva

Contexto da conversa de 23/10, pra quem for mexer na política depois:

- **Quem paga a renda é o tamanho do patrimônio**, não só a classe. Patrimônio-alvo = renda anual ÷ rendimento real retirável: 6% é otimista, 5% é a conta de planejamento e 4% é conservador.
- Pela conta "só FII" (dividendos de ~9–10% ao ano), o alvo cai pela metade, mas o rendimento é nominal. Gastar tudo faz a renda perder pra inflação, principalmente nos FIIs de papel. Por isso o planejamento usa o rendimento real.
- **Fase de construir**: pende pra FII + RF IPCA+, sem concentrar tudo. Ações BR geram renda e crescimento; um pouco de exterior protege numa crise do Brasil; cripto é pequena porque não paga renda. **Todo provento é reinvestido** (`/aporte` aceita somar os proventos).
- **Fase de usar**: FII (pagamento mensal; hoje isento de IR pra pessoa física, regra a acompanhar) e Tesouro IPCA+/Renda+.
- O que mais encurta o prazo é **aumentar o aporte** ao longo do tempo. A projeção disso entra na I4.

## 7. De onde vêm os dados

| Dado | Fonte | Observação |
|---|---|---|
| Posição na B3 (ações, FIIs, ETFs, Tesouro, CDBs registrados) | Planilha "Posição" da Área do Investidor da B3, enviada pro bot | Parser feito a partir de uma planilha real **anonimizada** (fixture), como nas notas fiscais |
| Ações americanas (Inter Global) e bitcoin (Inter) | Manual: `/pos CODIGO QTD` | Não aparecem na B3 |
| Renda fixa sem cotação | Valor atualizado da planilha da B3, ou manual | O motor só precisa do valor em R$ |
| Cotação B3 | brapi.dev, plano gratuito: token, 15 mil req/mês, 1 ativo por requisição, atualiza a cada 30 min | ~15 ativos × 1/dia ≈ 450 req/mês. Sem `BRAPI_TOKEN` só PETR4/VALE3/MGLU3/ITUB4 respondem (BOVA11 deu 401 no spike) |
| Cotação EUA | Yahoo Finance, endpoint `v8/finance/chart/<TICKER>` (sem chave) | Escolhido no spike de 23/10: ~200 ms, preço do fechamento anterior. Não é API oficial: se quebrar, troca o provider. Descartados: Stooq (CSV saiu do ar, 404) e Nasdaq (timeout pra cliente que não é navegador). Alpha Vantage/Finnhub exigem chave e ficam de reserva |
| Cotação BTC/BRL | Mercado Bitcoin, `api/v4/tickers?symbols=BTC-BRL` (sem chave) | Preço direto em BRL de exchange brasileira, ~200 ms. CoinGecko (`simple/price`) deu o mesmo valor (±0,3%) e fica como alternativa |
| Dólar (PTAX), CDI, IPCA | APIs do Banco Central (Olinda/SGS), gratuitas | Câmbio converte os ativos em USD; CDI e IPCA ficam pra I2. PTAX via `CotacaoDolarPeriodo` (últimos 7 dias, pega o último): a Olinda devolve 400 com `$orderby` ou parâmetro de nome curto, então a URL é montada à mão. SGS série 1 (mesmo valor) teve timeout de 10 s no spike |

As cotações ficam em cache no banco. O cron diário que já existe (`/cron/keep-alive`) passa a atualizar também as cotações. O `/aporte` usa o cache e só busca o que estiver velho, dentro de um limite de tempo.

## 8. Modelo de dados (migração `002_investimentos.sql`)

Prefixo `inv_` pra separar do módulo de gastos.

```
inv_members           (id, name, telegram_chat_id)                     -- o casal
inv_accounts          (id, name, institution, owner_id, kind)           -- kind: b3 | exterior | cripto | manual
inv_settings          (key, value jsonb)                                -- gasto_mensal, aporte_minimo_por_ordem
inv_goals             (id, code uq, name, kind, priority, target_amount, months_of_expenses,
                       target_date, monthly_amount, income_target_monthly, income_yield_aa,
                       expected_real_return_aa, max_share, active)      -- kind: reserva | mensal | datada | longo_prazo
inv_goal_class_targets(goal_id, class_code, target_pct)                 -- soma 1 por objetivo
inv_assets            (id, code uq, name, class_code, market, currency, price_source,
                       fractional, is_generic)
inv_holdings          (id, account_id, asset_id, goal_id, weight, quantity, manual_value,
                       value_updated_at, unique(account_id, asset_id))  -- quantidade 0 = "quero começar a comprar"
inv_prices            (asset_id, price_date, close, currency, source, fetched_at)
inv_market_series     (series, ref_date, value)                         -- USDBRL, CDI, IPCA, IBOV
inv_suggestions       (id, reference_date, amount, policy_snapshot jsonb, result jsonb,
                       status sugerido|executado|descartado, chat_id, created_at, decided_at)
inv_transactions      (id, account_id, asset_id, goal_id, type, quantity, unit_price, amount,
                       fees, currency, fx_rate, executed_at, source, external_ref uq)  -- log; usado em I2
```

RLS ligado em todas, sem policy, igual à Fase 1.

**Fonte da verdade da posição = `inv_holdings`** (planilha da B3 + manual + "fiz assim"). Montar a posição a partir das movimentações exige tratar desdobramento, bonificação e subscrição, e isso fica pra I2. `inv_transactions` começa como log.

**Política:** o banco é a verdade. `politica.yaml` é só o formato de edição: `carregar_politica.py` faz o upsert de objetivos, metas, ativos e pesos (posições só com `--com-posicoes`). **`politica.yaml` e planilhas da B3 nunca entram no git.**

## 9. Interface (Telegram)

| Comando | O que faz |
|---|---|
| `/aporte 1500` | Sugestão (texto da seção 5) com os botões **✅ Fiz assim** / **❌ Descartar**. Soma sozinho os proventos importados e ainda não reinvestidos (`/aporte 1500+87` força o valor à mão) |
| `/carteira` | Valor por objetivo e % por classe vs meta |
| `/metas` | Progresso de cada objetivo, aporte necessário, metas em risco, renda passiva equivalente |
| `/pos CODIGO QTD` ou `/pos CODIGO R$VALOR` | Atualiza posição manual (Inter Global, cripto, RF) |
| Enviar a planilha `.xlsx` da B3 | **Posição**: mostra as diferenças pra posição atual e pede confirmação; ativos fora da política são listados pra cadastro. **Movimentação**: registra os proventos novos, que entram no próximo `/aporte` |

"Fiz assim" soma as quantidades sugeridas às posições e grava em `inv_transactions` com `source='sugestao'`. Se a compra saiu diferente, corrige com `/pos` ou na próxima planilha da B3.

## 10. Trilha de investimentos (fases)

Roda **em paralelo** à validação da Fase 1, que só depende de tempo de uso com notas reais. A regra de não pular etapas vale dentro de cada trilha.

- **I1 — Onde aportar (MVP)**: motor ✅, simulador ✅, spike de cotações, migração, política no banco, cotações, planilha da B3, `/aporte` `/carteira` `/metas` `/pos`, "fiz assim".
  **Critério de saída:** `/carteira` batendo com o app do Inter (planilha da B3 + `/pos`). Os 2 aportes reais saíram do critério em 25/10/2026: no momento não há aporte.
- **I2 — Histórico e fechamento mensal**: movimentações da B3, proventos, rentabilidade (Modified Dietz mensal), comparação com CDI/IPCA/Ibovespa, cron mensal com resumo no Telegram.
- **I3 — Dashboard**: telas Carteira e Metas. **Pré-requisito: login** (hoje o `web/` não tem autenticação; Supabase Auth com os dois usuários).
- **I4 — Planejamento**: projeção de quando a renda passiva fica completa e simulações ("e se eu aportar R$ 500 a mais?", "e se essa meta for um ano depois?"). Gasto mensal real vindo do módulo de gastos alimenta a meta da reserva.

## 11. Fora de escopo (por enquanto)

Venda e rebalanceamento por venda, IR/DARF, ordens automáticas na corretora, integração direta com o Inter, ranking de ativos por indicador, preço-teto.

## 12. Riscos

- **Formato da planilha da B3 muda**: o parser falha alto e mostra a coluna que não achou. A fixture anonimizada pega isso nos testes.
- **Cotação indisponível**: a sugestão usa a última cotação do cache e mostra a data dela. Sem nenhuma cotação, o ativo vira sugestão em R$.
- **Política desatualizada** (ativo comprado fora do plano): a planilha da B3 lista ativos sem objetivo, e o `/carteira` mostra "fora da política".
