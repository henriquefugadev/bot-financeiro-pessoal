# CLAUDE.md — Sistema de Controle de Gastos e Ações

Este arquivo é o contexto de referência para o Claude Code CLI trabalhar neste projeto. Leia isso antes de propor ou implementar qualquer mudança.

## Visão geral

Sistema pessoal (uso individual, um único usuário) com dois módulos:

1. **Gastos** — captura de nota fiscal via foto, extração automática dos itens/preços/mercado via IA de visão, dashboard de gastos e chat para perguntas em linguagem natural.
2. **Investimentos** — acompanhamento de carteira de ações, fechamento mensal automatizado com relatório de rendimento, dashboard de investimentos.

Interfaces: **bot do Telegram** (captura + chat rápido) e **dashboard web** (visualização, gráficos, relatórios).

---

## Regras de negócio

### Módulo de gastos

- O usuário tira ou envia uma foto da nota fiscal pelo bot do Telegram.
- A foto é enviada para a **API do Gemini (modelo Flash)**, que extrai em formato JSON estruturado: nome do mercado, CNPJ (se legível), data da compra, lista de itens (nome, quantidade, preço unitário, preço total) e valor total da nota.
- **Validação obrigatória antes de gravar**: o backend soma os `total_price` de todos os itens extraídos e compara com o `total_amount` lido da nota.
  - Se a diferença for maior que uma tolerância pequena (ex: R$0,05, pra cobrir arredondamento), a gravação **não é automática** — o bot responde ao usuário no Telegram mostrando os itens extraídos e pede confirmação ou correção antes de persistir.
  - Se bater, grava direto sem fricção nenhuma pro usuário.
- Itens são vinculados a um mercado (`store`) identificado por CNPJ quando possível; se não tiver CNPJ legível, usa o nome do mercado como fallback de agrupamento (com fuzzy match pra evitar duplicar "Supermercado Extra" vs "EXTRA LTDA").
- **Comparação de preço**: o sistema não faz comparação de preço em tempo real com o mercado externo (não existe fonte pública confiável e gratuita pra isso). A comparação é feita **contra o histórico de compras do próprio usuário** — ex: "você pagou X no produto Y no mercado A da última vez, e Z no mercado B".
- Produtos são normalizados por nome (com possível uso de EAN se a nota trouxer) pra permitir comparação do "mesmo item" entre notas e mercados diferentes.

### Módulo de investimentos

- Ativos e transações (compra, venda, dividendo) são registrados manualmente pelo usuário (via bot ou dashboard) — não há integração automática com corretora nesta fase.
- Cotações atuais são buscadas periodicamente via **brapi.dev** (API gratuita de dados da B3).
- **Fechamento mensal automatizado** (rotina agendada, fim de cada mês):
  - Calcula rendimento por ativo e da carteira consolidada no período.
  - Compara com benchmarks de referência (CDI, Ibovespa) quando fizer sentido.
  - Analisa concentração/diversificação da carteira.
  - Envia um resumo pelo Telegram.
- **Importante — postura da IA sobre "onde reinvestir"**: o agente nunca deve dar recomendação de compra categórica (ex: "compre X"). Ele apresenta dados objetivos (rendimento, concentração, dividend yield histórico, comparação com benchmark) e no máximo sugere pontos de atenção ("sua carteira está concentrada em Y", "Z não paga dividendos há N meses"). A decisão final é sempre do usuário. Isso é uma regra de produto, não apenas de estilo de resposta — não implementar nenhum fluxo que gere ordens de compra automáticas ou recomendações de alocação como se fossem conselho financeiro definitivo.

### Chat / agente de IA (ambos os módulos)

- O agente usa a **API da Claude** com function calling, consultando o banco de dados pra responder perguntas em linguagem natural (ex: "quanto gastei em mercado esse mês?", "qual ação rendeu mais em 2026?").
- Roda tanto no chat do Telegram quanto (futuramente) embutido no dashboard web.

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

### Fase 2 — Chat com IA sobre gastos
- Agente com function calling (API da Claude) consultando o banco.
- Perguntas básicas: total por período, por categoria/mercado, por produto.
- Comparação de preço entre mercados baseada no histórico.

### Fase 3 — Dashboard web
- Next.js consumindo a mesma API/backend.
- Gráficos de gastos (por mês, por mercado, por categoria).
- Visualização de itens e histórico de notas.

### Fase 4 — Módulo de ações
- Registro manual de transações (compra/venda/dividendo).
- Integração com brapi.dev pra cotações.
- Rotina de fechamento mensal via **Vercel Cron Jobs** (configurado no `vercel.json`) + relatório automático via Telegram.
- Dashboard de carteira (rendimento, alocação, comparação com benchmark).

### Fase 5 (futuro, não iniciar sem validar as anteriores)
- Chat de IA embutido no dashboard web (não só no Telegram).
- Possível OCR/QR code da NFC-e como fonte secundária de validação, se a taxa de erro do Gemini se mostrar relevante no uso real.

---

## Stack técnica

- **Bot**: Python + `python-telegram-bot` (WEBHOOK obrigatório em serverless; polling apenas para dev rápido)
- **Backend / Bot / Dashboard**: deployados no **Vercel** (Python Runtime / Next.js); sem VPS
- **Banco**: Postgres (Supabase, free tier) — **dois projetos** (dev/staging e prod)
- **Imagens de nota fiscal**: **Supabase Storage** (bucket dedicado); nunca disco local (stateless)
- **Extração de nota fiscal**: API do Gemini (modelo Flash) — usar a AI Studio API key, **nunca habilitar billing** nesse projeto do Google Cloud pra não perder o tier gratuito
- **Cotações**: brapi.dev
- **Agente de IA (chat)**: API da Claude, com function calling contra o banco
- **Dashboard**: Next.js, hospedado no Vercel (free tier), gráficos com Recharts
- **Cron mensal**: Vercel Cron Jobs (`vercel.json`)

## Schema de banco (referência inicial — evoluir conforme necessário)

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

- Não implementar recomendações de compra automática de ações como se fossem conselho financeiro definitivo (ver seção de regras de negócio).
- Não fazer scraping de portais de SEFAZ nesta fase — decisão consciente de usar IA de visão em vez de QR code, pra manter o projeto simples de manter.
- Não habilitar billing no projeto do Google Cloud usado pra API do Gemini.
- Não pular a validação de soma dos itens antes de gravar uma nota no banco.
- Não avançar de fase sem o critério de saída da fase anterior atendido.
