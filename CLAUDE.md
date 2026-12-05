# CLAUDE.md — Sistema de Controle de Gastos e Ações

Este arquivo é o contexto de referência para o Claude Code CLI trabalhar neste projeto. Leia isso antes de propor ou implementar qualquer mudança.

## Visão geral

Sistema financeiro da família (hoje o casal: Henrique e a esposa, com carteira de investimentos única; os dois usam o bot) com dois módulos:

1. **Consumo** (mercado + combustível) — captura de nota fiscal via foto, extração automática dos itens/preços/mercado via IA de visão, abastecimentos (foto do cupom ou "abasteci 40L a 6,19"), métricas de consumo e perguntas em linguagem natural (RAG com pgvector + servidor MCP). **Não é controle de caixa** (decisão de 05/12/2026: o fluxo de caixa foi removido; as tabelas `cash_*` ficam como arquivo morto no banco).
2. **Investimentos** — política de investimentos do casal (objetivos + metas por classe), sugestão de onde aportar, acompanhamento da carteira, fechamento mensal e dashboard.

Interfaces: **bot do Telegram** (captura + chat rápido) e **dashboard web** (visualização, gráficos, relatórios).

---

## Regras de negócio

### Módulo de consumo

> Escopo desde 05/12/2026: só mercado e combustível, para ter noção de consumo, não controle financeiro.
> Métricas em `backend/app/consumo.py` (sempre SQL + aritmética, nunca LLM): gasto por semana/mês, por
> categoria de item e por item; histórico de um produto; vez mais barata e onde; quanto dura um produto
> (mediana de dias até a compra seguinte / quantidade); preço do litro e posto mais barato.
> Combustível: `backend/app/fuel.py` (parser determinístico do texto e item de combustível da nota).

- O usuário tira ou envia uma foto da nota fiscal pelo bot do Telegram.
- A foto é enviada para a **API do Gemini (modelo Flash)**, que extrai em formato JSON estruturado: nome do mercado, CNPJ (se legível), data da compra, lista de itens (nome, quantidade, preço unitário, preço total) e valor total da nota.
- **Validação obrigatória antes de gravar**: o backend soma os `total_price` de todos os itens extraídos e compara com o `total_amount` lido da nota.
  - Se a diferença for maior que uma tolerância pequena (ex: R$0,05, pra cobrir arredondamento), a gravação **não é automática** — o bot responde ao usuário no Telegram mostrando os itens extraídos e pede confirmação ou correção antes de persistir.
  - Se bater, grava direto sem fricção nenhuma pro usuário.
- Itens são vinculados a um mercado (`store`) identificado por CNPJ quando possível; se não tiver CNPJ legível, usa o nome do mercado como fallback de agrupamento (com fuzzy match pra evitar duplicar "Supermercado Extra" vs "EXTRA LTDA").
- **Comparação de preço**: o sistema não faz comparação de preço em tempo real com o mercado externo (não existe fonte pública confiável e gratuita pra isso). A comparação é feita **contra o histórico de compras do próprio usuário** — ex: "você pagou X no produto Y no mercado A da última vez, e Z no mercado B".
- Produtos são normalizados por nome (com possível uso de EAN se a nota trouxer) pra permitir comparação do "mesmo item" entre notas e mercados diferentes.

### Módulo de investimentos

> Design: `docs/2026-10-23-fase4-investimentos-design.md` · Plano: `docs/2026-10-23-fase4-investimentos-plan.md`

- Carteira única do casal, tudo no Inter: ações BR, FIIs, ETFs (BOVA11), renda fixa, ações americanas (Inter Global) e bitcoin.
- **Posições**: planilha de posição da Área do Investidor da B3 (enviada pro bot) + entrada manual pro que não aparece na B3 (Inter Global, cripto). `inv_holdings` é a fonte da verdade da posição; `inv_transactions` é log.
- **Política do casal**: objetivos (reserva, metas com data, longo prazo), prioridades, metas por classe e pesos por ativo. Editada em `politica.yaml` (fora do git) e carregada no banco.
- **Motor de aporte** (`backend/app/invest/engine.py`): determinístico e sem I/O. Divide o aporte entre os objetivos por prioridade (reserva → metas datadas pelo aporte mensal necessário → longo prazo com a sobra). Dentro do objetivo, manda o dinheiro pra classe/ativo mais abaixo da meta, sem nunca vender. Mudança de comportamento só com teste novo.
- Cotações via brapi.dev (B3), Banco Central (dólar, CDI, IPCA) e as fontes de EUA/cripto definidas no spike da I1, sempre com cache no banco.
- Fechamento mensal (I2): rendimento por ativo e da carteira, comparação com CDI/IPCA/Ibovespa, concentração, resumo pelo Telegram.
- **Postura sobre "onde aportar" (regra de produto):** o sistema **não escolhe estratégia nem opina sobre o mercado**. Quem define a política é o casal; o motor só aplica a política com aritmética. Toda sugestão mostra o porquê (% atual vs meta, quanto falta em cada objetivo). Nenhum LLM escolhe ativo: o chat de IA pode explicar uma sugestão, nunca inventar uma fora da política. Não implementar ordens automáticas, ranking de "melhores ações" nem recomendação de compra apresentada como conselho financeiro.

### Perguntas em linguagem natural (RAG + MCP)

- **RAG** (`backend/app/rag/`): cada nome de produto normalizado vira um embedding (`gemini-embedding-001`, 768 dim.) em `product_embeddings` (pgvector, índice HNSW, cosseno). A pergunta vira embedding, a busca acha os produtos parecidos e as métricas de `consumo.py` fazem a conta só com eles.
- **Ferramentas** (`backend/app/assistente/tools.py`): definidas uma vez, só leitura. Usadas pelo bot (function calling com o **Gemini**, `assistente/agent.py`; decisão de 05/12/2026 por já estar integrado e no tier gratuito) e pelo **servidor MCP** (`backend/mcp_server/server.py`, stdio, usuário Postgres só-leitura em `db/mcp_leitura.sql`).
- Regra: o LLM só redige; todo número vem do resultado de uma ferramenta. Investimentos: só `carteira` (leitura) e `simular_aporte` (roda o motor determinístico sem salvar); o LLM nunca sugere ativo por conta própria.

---

## Hospedagem e deploy

- Todo o projeto roda em **serverless**, sem VPS: backend (FastAPI) e bot do Telegram são deployados juntos no **Vercel** (Vercel suporta FastAPI nativamente via Python Runtime). O dashboard Next.js também vai no Vercel, no mesmo projeto ou em projeto separado.
- O bot do Telegram usa modo **WEBHOOK**, não polling. O Telegram chama um endpoint HTTP nosso a cada mensagem nova, em vez de um processo nosso ficar consultando continuamente. Isso é obrigatório para funcionar em serverless.
- Ambiente de desenvolvimento local continua com **Docker** (`docker-compose` com Postgres local), usado apenas para dev — não reflete o ambiente de produção.
- Ambiente de produção usa **dois projetos Supabase separados**: um de desenvolvimento/staging e um de produção, para nunca testar migration direto no banco com dados reais.
- Fechamento mensal automatizado usa **Vercel Cron Jobs** (não mais APScheduler ou cron tradicional), configurado no `vercel.json`.
- **IMPORTANTE: funções serverless são stateless e efêmeras** — não podem depender de armazenamento em disco local para persistir nada entre execuções. Por isso, as fotos de nota fiscal (campo `image_path` da tabela `receipts`) devem ser armazenadas no **Supabase Storage** (bucket dedicado), não em disco local do servidor.
- **Atenção ao timeout de função no plano gratuito do Vercel**: o processamento de uma nota fiscal (recebe imagem + chama API do Gemini + grava no banco) precisa caber dentro do limite de duração de função do plano Hobby. Se o processamento ultrapassar esse limite, considerar dividir em etapas assíncronas.

---

## Plano de ação — fases

Cada fase deve ser um incremento funcional e testável antes de avançar pra próxima. Não pular etapas.

### Fase 1 — Captura + banco
- Bot do Telegram recebendo foto via **WEBHOOK** (não polling em produção; polling opcional só para teste rápido local sem expor URL pública).
- Integração com API do Gemini pra extração estruturada.
- Lógica de validação por soma (bate vs não bate).
- Persistência no Postgres (Supabase, projeto de staging/dev separado do de prod).
- Imagens armazenadas no **Supabase Storage**, não em disco local (stateless).
- **Critério de saída da fase**: usar de verdade por 1-2 semanas com notas reais antes de avançar, pra validar taxa de acerto da extração.

### Fase 2 — Chat com IA sobre gastos (feito em dez/2026 como RAG + MCP; ver acima)
- Agente com function calling (API da Claude) consultando o banco.
- Perguntas básicas: total por período, por categoria/mercado, por produto.
- Comparação de preço entre mercados baseada no histórico.

### Fase 3 — Dashboard web
- Next.js consumindo a mesma API/backend.
- Gráficos de gastos (por mês, por mercado, por categoria).
- Visualização de itens e histórico de notas.

### Fase 4 — Investimentos (trilha paralela)
Não depende do módulo de gastos, então roda em paralelo à validação da Fase 1 (que só precisa de tempo de uso). A regra de não pular etapas vale dentro de cada trilha. Detalhes no design e no plano em `docs/`.
- **I1 — Onde aportar**: política no banco, planilha da B3, cotações, `/aporte` `/carteira` `/metas` `/pos`. **Critério de saída:** `/carteira` batendo com o app do Inter depois de importar a planilha da B3 e lançar o resto com `/pos` (os aportes reais ficam pra quando houver dinheiro pra aportar; decisão de 25/10/2026).
- **I2 — Histórico e fechamento mensal**: movimentações e proventos, rentabilidade, CDI/IPCA/Ibovespa, fechamento mensal via **Vercel Cron Jobs** (`vercel.json`) + resumo no Telegram.
- **I3 — Dashboard de carteira e metas** (precisa de login antes).
- **I4 — Planejamento**: projeções e simulações; gasto mensal real alimentando a meta da reserva.

### Fase 5 (futuro, não iniciar sem validar as anteriores)
- Chat de IA embutido no dashboard web (não só no Telegram).
- Possível OCR/QR code da NFC-e como fonte secundária de validação, se a taxa de erro do Gemini se mostrar relevante no uso real.

---

## Stack técnica

- **Bot**: Python + FastAPI chamando a Bot API do Telegram direto via `httpx` (sem framework de bot); WEBHOOK obrigatório em serverless
- **Backend / Bot / Dashboard**: deployados no **Vercel** (Python Runtime / Next.js); sem VPS
- **Banco**: Postgres (Supabase, free tier) — **dois projetos** (dev/staging e prod)
  - Backend conecta pelo **Transaction pooler** do Supabase (porta 6543) com `NullPool`; RLS ligado em todas as tabelas sem policy (chave pública não lê nada).
- **Imagens de nota fiscal**: **Supabase Storage** (bucket dedicado); nunca disco local (stateless)
- **Extração de nota fiscal**: API do Gemini (modelo Flash) — usar a AI Studio API key, **nunca habilitar billing** nesse projeto do Google Cloud pra não perder o tier gratuito
  - Modelos configuráveis em `GEMINI_MODELS` (lista com fallback quando um dá 429/404). Imagem vai inline (base64) e a resposta é forçada por JSON schema (`backend/app/services/extractor.py`).
- **Cotações**: brapi.dev (B3) e API do Banco Central (dólar, CDI, IPCA); EUA e cripto definidos no spike da I1
- **Perguntas (chat)**: Gemini com function calling (bot) + servidor MCP (qualquer cliente MCP); embeddings `gemini-embedding-001` + pgvector
- **Dashboard**: Next.js, hospedado no Vercel (free tier), gráficos com Recharts
- **Cron mensal**: Vercel Cron Jobs (`vercel.json`)

## Schema de banco (referência inicial — evoluir conforme necessário)

> **Schema oficial atual: `db/migrations/*.sql`** (espelhado em `backend/app/models.py`). O bloco abaixo é a referência original; a Fase 1 adicionou `items_sum`, `access_key`, `confirmation_mode`, `pending_receipts`, `processed_updates` etc. Toda mudança de schema = novo arquivo `db/migrations/00N_*.sql` + ajuste no `models.py`. Investimentos usam tabelas com prefixo `inv_` (`002_investimentos.sql`), que substituem `assets`/`transactions` do bloco abaixo.

```sql
create table stores (
  id uuid primary key default gen_random_uuid(),
  cnpj text unique,
  name text not null,
  address text
);

create table receipts (
  id uuid primary key default gen_random_uuid(),
  store_id uuid references stores(id),
  purchased_at timestamptz not null,
  total_amount numeric(10,2) not null,
  extraction_confirmed boolean default false, -- true quando a soma bateu ou o usuário confirmou manualmente
  raw_extraction jsonb,   -- resposta bruta do Gemini, pra debug/reprocessamento
  image_path text,
  created_at timestamptz default now()
);

create table receipt_items (
  id uuid primary key default gen_random_uuid(),
  receipt_id uuid references receipts(id),
  product_name text not null,
  product_code text,       -- EAN se disponível
  quantity numeric(10,3) not null,
  unit_price numeric(10,4) not null,
  total_price numeric(10,2) not null
);

create table assets (
  id uuid primary key default gen_random_uuid(),
  ticker text unique not null,
  name text
);

create table transactions (
  id uuid primary key default gen_random_uuid(),
  asset_id uuid references assets(id),
  type text check (type in ('buy','sell','dividend')),
  quantity numeric(14,6),
  price numeric(14,4),
  transacted_at timestamptz not null
);
```

---

## Decisões de design (dashboard web)

Princípio geral: **simples, funcional, fácil de interagir, bonito** — sem exagero visual. Prioridade é legibilidade dos números e clareza dos gráficos, não decoração.

- **Estilo geral**: flat, sem gradientes, sem sombras pesadas, sem efeitos decorativos. Cantos arredondados sutis (8px em controles, 12px em cards).
- **Paleta**: base neutra (branco/cinza claro no modo claro, cinza escuro no modo escuro) com **no máximo 2-3 cores de destaque**:
  - Uma cor para valores positivos/rendimento (verde)
  - Uma cor para valores negativos/gastos (o padrão deve ser neutro pra gastos — gasto não é "erro", é cor neutra/azul; reservar vermelho só pra alertas reais, tipo estouro de orçamento)
  - Uma cor de destaque pra ações primárias (botões, links)
- **Tipografia**: uma família sans-serif só, no máximo dois pesos (regular e medium/bold). Nada de mais de 3 tamanhos de fonte na mesma tela.
- **Gráficos**: preferir gráficos de linha (evolução no tempo) e barra (comparação entre categorias/mercados) — simples e direto. Evitar pizza/donut quando barra resolver melhor. Sempre com legenda clara e não depender só de cor pra diferenciar categorias (usar padrão/label também).
- **Modo escuro**: suportar desde o início, não como adição posterior.
- **Mobile-first**: o usuário provavelmente vai abrir o dashboard pelo navegador do celular às vezes — layout deve funcionar bem em tela estreita antes de otimizar pra desktop.
- **Densidade de informação**: dashboard principal deve caber a visão geral (total do mês, comparação com mês anterior, top categorias/mercados, rendimento da carteira) sem scroll excessivo. Detalhes (lista de itens, histórico completo) ficam em telas/seções secundárias, não na home.

---

## O que evitar

- Não deixar IA/LLM escolher ativo nem gerar recomendação fora da política do casal. O motor de aporte só aplica a política (ver regras de negócio).
- Não commitar dados financeiros reais (`politica.yaml`, planilhas da B3, posições): o repositório tem remoto público. Fixtures sempre anonimizadas.
- Não fazer scraping de portais de SEFAZ nesta fase — decisão consciente de usar IA de visão em vez de QR code, pra manter o projeto simples de manter.
- Não habilitar billing no projeto do Google Cloud usado pra API do Gemini.
- Não pular a validação de soma dos itens antes de gravar uma nota no banco.
- Não avançar de fase sem o critério de saída da fase anterior atendido.
