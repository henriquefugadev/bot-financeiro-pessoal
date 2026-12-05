# Fase 3 — Dashboard web (fluxo de caixa, notas, carteira) — design

Data: 25/10/2026 · Plano: `docs/2026-10-25-fase3-dashboard-plan.md`

## 1. Por quê

O bot resolve a captura, mas não dá pra **ver** o mês nem **corrigir** nada. O casal quer abrir o
navegador e saber quanto entrou, quanto saiu, quanto sobrou e onde foi o dinheiro. A esposa vai
usar mais pelo celular; o Henrique, pelo computador. Os dois têm que ser primeira classe.

Pedido literal (brainstorm de 25/10): "ver primeiro quanto a gente gastou no total, quanto de
aluguel, luz, internet; clicando em cada um, ver os detalhes — no mercado, quanto comprou de ovo
esse mês e mês passado, quanto foi e em qual mercado".

## 2. Objetivos

1. **Login** (Supabase Auth, e-mail + senha, só os dois do casal). Sem login nada de dado real sai.
2. **Fluxo de caixa do mês**: entrou, saiu, sobrou; comparação com o mês anterior; gastos por
   categoria; navegar entre meses.
3. **Drill-down**: categoria → lançamentos; Mercado → por mercado + produtos; produto → histórico
   (mês atual vs anterior, últimas compras com preço unitário e mercado, onde foi mais barato).
4. **Lançamentos sem nota** (aluguel, luz, internet, salário…): criar, editar e excluir, pelo site
   **e pelo bot**. Entradas (dinheiro que entra) também.
5. **Gastos fixos**: aluguel/internet etc. cadastrados uma vez e lançados sozinhos todo mês;
   cada mês gerado pode ser editado ou excluído sem afetar os outros.
6. **Notas fiscais**: lista, detalhe com itens e foto, trocar a categoria, **excluir** (com a foto
   do bucket), e **enviar nota nova pelo site** usando o mesmo fluxo do bot (Gemini + validação
   de soma; se não bater, mostra os itens e pede "salvar com total / com soma / descartar").
7. **Carteira**: valor por objetivo, % por classe vs meta, fora da política, e metas — os mesmos
   números de `/carteira` e `/metas`.
8. Publicado no Vercel sem quebrar o bot (`/health`, `/webhook/*`, `/cron/*`).

## 3. Não-objetivos (agora)

- Editar a política de investimentos, importar planilha da B3, `/aporte` pelo site (fica no bot).
- Chat de IA no site (Fase 5). Orçamento por categoria / alertas. Importar extrato bancário.
- Editar item a item de uma nota (dá pra trocar categoria ou excluir a nota e reenviar).

## 4. Anti-objetivos

- Dado financeiro acessível sem login, ou acessível pra qualquer conta além das duas permitidas.
- Gasto pintado de vermelho (gasto é neutro/azul; vermelho só pra alerta real).
- Qualquer sugestão de investimento que não venha do motor/política.
- Mexer no webhook a ponto de o bot parar.

## 5. Arquitetura (decisões)

**Toda a lógica e o acesso ao banco ficam no backend Python** (FastAPI), em rotas novas `/api/*`.
O site Next.js só desenha. Motivo: carteira/metas, upload com Gemini e exclusão no Storage já
existem em Python e têm testes; duplicar em TypeScript criaria duas fontes da verdade. Também
mantém RLS "ligado sem policy" — o banco continua fechado pra chave pública.

```
navegador ──(sessão Supabase Auth)──▶ Next.js (projeto Vercel "web", root web/)
                                       │ rewrite /api/* (mesma origem, sem CORS)
                                       ▼
                         FastAPI api/index.py (projeto Vercel do bot)
                         Authorization: Bearer <access_token do Supabase>
                         → valida o token em {SUPABASE_URL}/auth/v1/user (cache 5 min)
                         → e-mail precisa estar em WEB_ALLOWED_EMAILS
```

- **Dois projetos Vercel** (o CLAUDE.md permite): o do bot continua como está (só ganha a rota
  `/api/(.*)` no `vercel.json`); o do site é um projeto novo com Root Directory `web/`. Assim um
  build quebrado do site nunca derruba o webhook. O Next reescreve `/api/:path*` pra
  `BACKEND_URL/api/:path*`.
- **Auth no backend**: em vez de validar JWT localmente (o Supabase pode usar chave assimétrica ou
  HS256 legado), o backend pergunta ao próprio Supabase quem é o dono do token. Uma chamada por
  token novo, cacheada em memória. Lista de e-mails permitidos em `WEB_ALLOWED_EMAILS`.
- **Proteção no Next**: middleware com `@supabase/ssr` redireciona pra `/login` sem sessão.
  Cadastro público desligado no Supabase; as duas contas são criadas pelo Henrique no painel.
- **Upload pelo site**: a imagem é reduzida no navegador (lado maior ≤ 2000 px, JPEG) antes de
  subir, pra caber no limite de 4,5 MB do corpo de função do Vercel. PDF vai como está (≤ 4 MB).

## 6. Dados (migração `003_fluxo_caixa.sql`)

- `cash_entries` — lançamento do fluxo de caixa sem nota:
  `id, kind ('entrada'|'saida'), category text, description text, amount numeric(12,2) > 0,
  occurred_on date, recurring_id → cash_recurring (null), ref_month date (1º dia; só p/ gerados),
  source ('site'|'bot'|'fixo'), created_by text, deleted_at timestamptz, created_at`.
  `unique (recurring_id, ref_month)` impede gerar o mesmo fixo 2× no mês.
- `cash_recurring` — gasto/entrada fixa: `id, kind, category, description, amount, day_of_month
  (1–28), start_month date, end_month date null, active bool, created_at`.
- `receipts.category text not null default 'Mercado'` — nota entra no fluxo com essa categoria.
- `pending_receipts.chat_id` passa a aceitar null (pendência criada pelo site).
- RLS ligado sem policy nas tabelas novas, igual às outras.

**Gastos fixos são gerados "na leitura"**: ao abrir um mês até o mês atual, o backend cria os
lançamentos que faltam dos fixos ativos naquele mês (idempotente pela unique). Sem cron novo.
Excluir um lançamento gerado marca `deleted_at` (senão ele voltaria na próxima leitura); os
lançamentos manuais são apagados de verdade. Editar o fixo muda só os meses ainda não gerados.

**Categorias**: texto livre com sugestões fixas no código —
saídas: Moradia, Aluguel, Condomínio, Luz, Água, Gás, Internet, Celular, Mercado, Farmácia,
Saúde, Transporte, Combustível, Educação, Lazer, Restaurante, Assinaturas, Impostos, Outros;
entradas: Salário, Renda extra, Rendimentos, Outros. Normalizada (capitaliza, sem espaço sobrando)
pra "luz" e "Luz" caírem juntas.

**Fluxo do mês** = entradas (`cash_entries` entrada) − saídas (`cash_entries` saída + notas pelo
`total_amount`, agrupadas por `receipts.category`). Mês no fuso `APP_TIMEZONE`.

## 7. API (`/api/*`, todas exigem login)

| Método | Rota | O quê |
|---|---|---|
| GET | `/api/me` | e-mail do usuário |
| GET | `/api/cashflow?month=AAAA-MM` | entrou/saiu/sobrou, mês anterior, categorias (valor, qtd, fonte) |
| GET | `/api/cashflow/category?month=&name=&kind=` | lançamentos + notas da categoria no mês |
| GET | `/api/cashflow/history?months=12` | série mensal entrou/saiu (gráfico de linha) |
| GET/POST | `/api/entries` · PATCH/DELETE `/api/entries/{id}` | lançamentos |
| GET/POST | `/api/recurring` · PATCH/DELETE `/api/recurring/{id}` | fixos |
| GET | `/api/categories` | sugestões + categorias já usadas |
| GET | `/api/receipts?month=` · GET/PATCH/DELETE `/api/receipts/{id}` | notas (detalhe traz URL assinada da foto) |
| POST | `/api/receipts/upload` (multipart) | mesmo fluxo do bot → `saved` / `pending` / `duplicate` / erro |
| POST | `/api/receipts/pending/{id}` `{action: total|sum|discard}` | resolve a pendência |
| GET | `/api/stores?month=` | gasto por mercado no mês |
| GET | `/api/products?month=&q=` | produtos do mês (total, qtd) com busca |
| GET | `/api/products/history?name=` | compras do produto (normalizado) nos últimos 12 meses |
| GET | `/api/portfolio` | objetivos, classes vs meta, ativos, fora da política, data das cotações |
| GET | `/api/goals` | progresso das metas e aporte mensal pedido |

Valores monetários saem como string decimal ("1234.50") pra não perder centavo no JSON.

## 8. Bot

- `/gasto 120,50 luz conta de outubro` · `/entrada 5000 salário` — valor, categoria (1ª palavra,
  casada com as sugestões; se não casar vira "Outros" e a palavra entra na descrição), descrição
  opcional; data = hoje. Responde com o lançamento e um botão "Desfazer".
- `/ajuda` ganha as duas linhas. Gastos fixos são geridos só pelo site.

## 9. Telas

Navegação: barra inferior no celular (Caixa · Notas · Carteira · Mais), barra lateral no desktop.

1. **Login** — e-mail e senha.
2. **Caixa (home)** — seletor de mês ‹ ›; três números (Entrou, Saiu, Sobrou — sobrou verde se
   positivo, vermelho se negativo, porque gastar mais do que entrou é alerta real); "vs mês anterior";
   lista de categorias com barra proporcional (azul); botão "+ Lançar". No desktop, ao lado, o
   gráfico de linha entrou × saiu dos últimos 12 meses e barras por categoria.
3. **Categoria** — total, mês anterior, lista de lançamentos/notas; tocar abre edição (lançamento)
   ou detalhe (nota). Para Mercado (ou qualquer categoria com notas): blocos "Por mercado" e
   "Produtos" com busca.
4. **Produto** — este mês vs anterior (valor e quantidade), últimas compras (data, mercado, preço
   unitário), mais barato no período.
5. **Lançar / editar** — saída/entrada, valor, categoria (com sugestões), descrição, data,
   "repetir todo mês" (vira fixo). Excluir com confirmação.
6. **Notas** — lista do mês (mercado, data, total, nº de itens), botão "Enviar nota"; detalhe com
   foto, itens, categoria editável e excluir (confirmação).
7. **Carteira** — total, cartões por objetivo com barras % atual vs meta por classe, ativos,
   fora da política, metas com progresso. Verde só em rendimento/progresso.
8. **Mais** — gastos fixos (lista, editar, pausar), tema claro/escuro, sair.

Visual: segue "Decisões de design" do CLAUDE.md — flat, uma família sans (Inter), dois pesos,
cantos 8/12 px, modo escuro desde o início (segue o sistema, com troca manual), números tabulares.

## 10. Testes

- Backend: pytest (SQLite), TDD para fluxo de caixa, fixos, auth, rotas, upload (extrator falso),
  exclusão (Storage falso), bot `/gasto` `/entrada`.
- Web: Vitest para formatação (R$, mês) e navegação de mês; build do Next sem erro.
- Manual: login, lançar/editar/excluir, excluir nota, carteira batendo com `/carteira`.

## 11. Decisões tomadas por mim (pra revisar)

- Dois projetos Vercel em vez de um; lógica toda no Python.
- Fixos gerados na leitura do mês, sem cron.
- Nota entra no fluxo com categoria "Mercado" por padrão, editável no site.
- `/gasto` e `/entrada` no bot; fixos só no site.
- Sem orçamento/alertas nesta fase.
