# Fase 4 / I1 — "Onde aportar": plano de implementação

> **Para o Claude Code:** leia antes `CLAUDE.md` e [`2026-10-23-fase4-investimentos-design.md`](2026-10-23-fase4-investimentos-design.md).
> Faça uma tarefa por vez, com testes, e um commit por tarefa. Não avance sem os testes passando.

**Meta:** o casal manda `/aporte 1500` no Telegram e recebe a divisão do aporte calculada a partir da política deles, com posições vindas da planilha da B3 e cotações atualizadas.

**Arquitetura:** módulo `backend/app/invest/` dentro do mesmo FastAPI/bot. O motor é puro (sem I/O). Banco, cotações e Telegram ficam em volta dele.

**Restrições globais**
- O motor (`engine.py`) não muda de comportamento sem teste novo cobrindo a mudança.
- Nenhum LLM escolhe ativo. Toda sugestão mostra % atual vs meta.
- Dados reais (`politica.yaml`, planilhas da B3) **nunca** no git: o repositório tem remoto público. Fixtures sempre anonimizadas.
- Valores monetários em `Decimal`. No banco, `numeric`.
- Schema novo = `db/migrations/002_investimentos.sql` + `models.py` andando juntos (padrão da Fase 1).
- Tudo tem que caber no limite de tempo de função do Vercel Hobby: cotação vem do cache, com refresh limitado no tempo.

---

### Tarefa 0 — Motor de aporte + simulador ✅ (feito no Cowork, 23/10)

Arquivos: `backend/app/invest/{__init__,engine,policy,report}.py`, `backend/scripts/simular_aporte.py`, `backend/tests/test_invest_engine.py`, `politica.example.yaml`, `.gitignore` (`politica.yaml`), `backend/requirements-dev.txt` (`pyyaml`).

Tipos de objetivo suportados: `reserva`, `mensal` (valor fixo), `datada`, `longo_prazo` (com meta opcional de renda passiva). Também cobre o estado "aguardando a reserva" e o **reinvestimento de proventos** (`suggest(..., reinvest=...)`, `reinvestir_proventos_em` na política, `--proventos` no simulador).

- [ ] Rodar a suíte inteira no Windows: `pip install -r backend/requirements-dev.txt` e `cd backend && python -m pytest -q` (os 33 testes do motor passaram isolados; confirmar junto com os 59 da Fase 1)
- [ ] `python backend/scripts/simular_aporte.py 1500` (usa `politica.yaml`, que já existe localmente com a política real e fica fora do git)
- [ ] Commit: `feat(invest): motor de aporte, política em YAML e simulador`

### Tarefa 1 — Spike das fontes de cotação

Objetivo: decidir as fontes de EUA e BTC/BRL com dados reais, antes de escrever os providers.

- [ ] `backend/scripts/spike_cotacoes.py`: busca 1 ticker B3 (brapi, com `BRAPI_TOKEN`), 1 ação/ETF americano, BTC em BRL e PTAX do dólar (BCB Olinda). Imprime preço, data/hora do dado e latência.
- [ ] Comparar 2 candidatos pra EUA e 2 pra BTC: plano gratuito, exige chave?, limite, atraso, estabilidade.
- [ ] Registrar a escolha na seção 7 do design e as variáveis novas em `.env.example`.
- [ ] Commit: `chore(invest): spike de fontes de cotação`

### Tarefa 2 — Migração 002 + modelos

- [ ] `db/migrations/002_investimentos.sql` com as tabelas da seção 8 do design (atenção a `inv_goals.monthly_amount`, `income_target_monthly`, `income_yield_aa`): idempotente, RLS ligado, índices em `inv_prices(asset_id, price_date desc)` e `inv_holdings(goal_id)`. `check` em `kind`, `type`, `status`, `source`.
- [ ] Classes como `check (class_code in ('RF','ACOES_BR','FII','EXTERIOR','CRIPTO'))`, sem tabela própria por enquanto.
- [ ] `models.py`: classes SQLAlchemy equivalentes (tipos genéricos, pra rodar em SQLite nos testes). Incluir as tabelas novas na lista `TABLES` do `conftest.py`.
- [ ] Teste: cria tudo em SQLite, insere um objetivo/ativo/posição e lê de volta. Com `TEST_DATABASE_URL`, roda o SQL da migração no Postgres local.
- [ ] Commit: `feat(invest): schema de investimentos (002)`

### Tarefa 3 — Política no banco

- [ ] `backend/app/invest/repository.py`:
  - `upsert_policy(session, data: dict, with_positions: bool)`: grava objetivos, metas por classe, ativos, holdings e pesos. Sem `with_positions`, não mexe em `quantity`/`manual_value`.
  - `load_policy_from_db(session, prices: dict[str, Decimal], usd_brl) -> Policy`: monta os mesmos `Goal`/`AssetPosition` do `policy.py`. Valor = `quantity × preço`; sem preço, usa `manual_value`.
- [ ] `backend/scripts/carregar_politica.py [--com-posicoes] [arquivo]`, usando `DATABASE_URL` do `.env`.
- [ ] Teste de ida e volta: `politica.example.yaml` → banco → `Policy` gera **a mesma sugestão** que `load_policy(yaml)`.
- [ ] Commit: `feat(invest): política persistida no banco`

### Tarefa 4 — Cotações

- [ ] `backend/app/invest/prices.py`: `Protocol PriceProvider.fetch(codes) -> dict[str, Quote]` (`Quote = price, currency, as_of`). Implementações: `BrapiProvider` (1 ticker por requisição, sequencial, respeita 429), as fontes escolhidas na Tarefa 1, e `BcbProvider` (PTAX; CDI/IPCA ficam pra I2).
- [ ] `refresh_prices(session, providers, budget_s=8)`: atualiza só o que estiver velho (> 20h), grava em `inv_prices`/`inv_market_series` e para quando o orçamento de tempo acaba.
- [ ] `latest_prices(session)`: última cotação de cada ativo + data.
- [ ] Ligar no `/cron/keep-alive` (mesma rota; o Hobby só roda cron 1×/dia).
- [ ] Testes com `httpx.MockTransport`: sucesso, 429, timeout, ativo inexistente. Sem rede nos testes.
- [ ] Commit: `feat(invest): cotações com cache (brapi, BCB, EUA, cripto)`

### Tarefa 5 — Planilhas da B3 (Posição e Movimentação)

Duas planilhas da Área do Investidor importam: **Posição** (o que existe hoje → `inv_holdings`) e **Movimentação** (o que aconteceu → proventos a reinvestir). As reais ficam em `b3/` (fora do git).

- [ ] Fixtures anonimizadas em `backend/tests/fixtures/`: `b3_posicao.xlsx` (pedir ao Henrique) e `b3_movimentacao.xlsx` (a partir de `b3/movimentacao-2026-10-23-*.xlsx`, já existe). Trocar códigos de CDB e conta, mexer em quantidades e valores, manter abas e colunas.
- [ ] Movimentação, colunas confirmadas no arquivo real: `Entrada/Saída, Data, Movimentação, Produto, Instituição, Quantidade, Preço unitário, Valor da Operação` (uma aba, data `dd/mm/aaaa`, `-` quando não há valor). Provento = `Credito` com Movimentação em `Rendimento`, `Dividendo` ou `Juros Sobre Capital Próprio` → `inv_transactions` (`type` rendimento/dividendo/jcp, `source='b3_import'`, `external_ref` = hash de data+movimentação+produto+valor, pra reimportar sem duplicar). Código = texto antes do primeiro ` - ` em `Produto`.
- [ ] Armadilhas vistas no arquivo real:
  - **"Investimento automático" do Inter:** todo crédito na conta vira um CDB do banco (`APLICAÇÃO`) e todo gasto vira `RESGATE ANTECIPADO/`. Esses CDBs são o saldo da conta corrente, não carteira. Por padrão ficam como **caixa (fora dos objetivos)**; o casal pode mapear algum CDB pra reserva.
  - O provento cai na conta e no dia seguinte aparece como `APLICAÇÃO` em CDB do mesmo valor. Não contar duas vezes.
  - **Ativos emprestados** (`Empréstimo`/`Transferência`, ex: BOVA11 no aluguel do Inter): continuam do investidor. Na Posição, somar a quantidade emprestada.
  - Direitos de subscrição (`KNCR12`, `XPML12`): ignorar na posição (no futuro, alerta de direito não exercido).
- [ ] `backend/app/invest/b3_import.py` (`openpyxl`, adicionar em `requirements.txt`): lê as abas que existirem (ações, BDR, ETF, fundos/FII, renda fixa, Tesouro Direto) → `list[B3Position(code, kind, quantity, value, institution)]`. Achar colunas pelo nome, não pela posição. Coluna obrigatória faltando = erro que diz qual.
- [ ] `diff_positions(session, positions)`: novas, alteradas, zeradas e "fora da política". Aplicar só depois de confirmar.
- [ ] No `bot.py`: documento `.xlsx` (mime de planilha) vai pro import, em vez da mensagem "esse tipo de arquivo eu não leio". Mostra o diff com botões **Aplicar** / **Cancelar** (callback com prefixo próprio, ex. `iv`).
- [ ] O bot aceita as duas planilhas: detecta o tipo pelas colunas. A Movimentação responde algo como "R$ 65,72 de proventos novos, vão entrar no próximo /aporte".
- [ ] Testes: parsers com as fixtures, diff, dedupe de proventos, fluxo do bot com Telegram falso (padrão do `test_bot.py`).
- [ ] Commit: `feat(invest): importa posição e proventos das planilhas da B3`

### Tarefa 6 — Comandos do bot

- [ ] **Proventos são sempre reinvestidos** (decisão do casal, 23/10). O `/aporte` soma sozinho os proventos importados que ainda não foram reinvestidos e passa como `suggest(..., reinvest={policy.reinvest_goal: total})`. Eles vão direto pro objetivo de renda passiva, mesmo durante a reserva. O "Fiz assim" marca esses proventos como reinvestidos (ligar as `inv_transactions` à sugestão).
- [ ] `/aporte <valor>`: valida o valor (aceita `1500`, `1.500`, `1500,50`; `1500+87,30` força proventos à mão), atualiza cotações velhas, monta a `Policy` do banco, roda `suggest`, grava em `inv_suggestions` (snapshot da política e o resultado em JSON) e responde com `format_suggestion(html=True)` + botões **✅ Fiz assim** / **❌ Descartar**. Mostra a data da cotação mais antiga usada.
- [ ] `/carteira`, `/metas`: textos novos em `report.py` (sem I/O, testáveis).
- [ ] `/pos CODIGO QTD` e `/pos CODIGO R$VALOR`: atualiza `inv_holdings`. Código desconhecido = erro amigável dizendo pra cadastrar na política.
- [ ] Atualizar `/ajuda` e `messages.HELP`.
- [ ] Testes de cada comando, inclusive com entradas inválidas.
- [ ] Commit: `feat(invest): comandos /aporte /carteira /metas /pos`

### Tarefa 7 — "Fiz assim"

- [ ] Callback idempotente (sugestão `sugerido` → `executado`; clicar de novo não faz nada): soma as quantidades às `inv_holdings` (RF/genérico soma em `manual_value`) e grava `inv_transactions` (`type='compra'`, `source='sugestao'`, `external_ref = suggestion_id:asset`).
- [ ] "Descartar" → `descartado`.
- [ ] Testes: dupla execução, sugestão de outro chat, sugestão antiga.
- [ ] Commit: `feat(invest): registrar aporte executado`

### Tarefa 8 — Fechamento da I1

- [ ] README: status, comandos, como carregar a política.
- [ ] `/health` mostra se `BRAPI_TOKEN` e as outras chaves existem (sem expor valor).
- [ ] Deploy no projeto de **dev** do Supabase, rodar a migração 002, carregar a política real com `--com-posicoes` e mandar a planilha da B3.
- [ ] **Critério de saída da I1:** `/carteira` batendo com o app do Inter (planilha da B3 + `/pos`). Os 2 aportes reais saíram do critério em 25/10/2026.
