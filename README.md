# Bot financeiro pessoal: consumo de mercado e combustível

Bot do Telegram + API FastAPI + dashboard Next.js que lê **fotos de notas fiscais** com IA de visão,
registra **abastecimentos** e responde perguntas como *"quanto tempo dura uma cartela de ovo?"* com
**RAG sobre Postgres/pgvector**. As mesmas ferramentas ficam disponíveis para qualquer cliente
**MCP** (Claude Desktop, Claude Code, MCP Inspector) por um **servidor MCP** só leitura.

> *Personal finance bot: receipt OCR with Gemini, consumption metrics, RAG over pgvector and a read-only MCP server.*

| Consumo da semana/mês | Combustível | Produto (celular) |
|---|---|---|
| ![Consumo](docs/img/consumo.png) | ![Combustível](docs/img/combustivel.png) | ![Produto](docs/img/produto-celular.png) |

<sub>Prints com dados fictícios (`backend/app/demo.py`).</sub>

## O que ele faz

| Você faz | O sistema faz |
|---|---|
| Manda a foto da nota do mercado no Telegram | Gemini extrai mercado, itens, preços e **categoria de cada item** em JSON (schema forçado); o backend confere a soma dos itens com o total antes de gravar |
| Manda a foto do cupom do posto | O item de combustível vira um abastecimento (litros, preço/L, total, posto, data) |
| Escreve `abasteci 40L a 6,19 no Shell` | Parser determinístico (sem IA) grava o abastecimento, com botão de desfazer |
| `/semana`, `/mes`, `/combustivel` | Quanto gastou e com o quê; preço do litro e posto mais barato |
| Pergunta em texto livre: *"onde o café saiu mais barato?"* | **RAG**: busca semântica do produto + métrica em SQL + resposta redigida pelo LLM |

Módulo de **investimentos**, mantido como estava: um motor determinístico divide o aporte do mês
seguindo uma política escrita pelo usuário. Pelo chat e pelo MCP dá para ver a carteira e **simular** um
aporte, mas quem decide é sempre o motor: nenhum LLM escolhe ativo.

## Arquitetura

```mermaid
flowchart LR
    TG[Telegram] -- webhook --> API[FastAPI na Vercel]
    WEB[Next.js] -- /api --> API
    API -- foto --> GEM[Gemini Flash<br/>extração JSON]
    API -- texto --> EMB[gemini-embedding-001]
    API -- function calling --> LLM[Gemini Flash]
    API --> PG[(Postgres Supabase<br/>+ pgvector)]
    MCPC[Cliente MCP<br/>Claude Desktop / Inspector] -- stdio --> MCP[Servidor MCP<br/>só leitura]
    MCP --> PG
```

- **Uma lista de ferramentas, dois consumidores**: `backend/app/assistente/tools.py` define as ferramentas
  (nome, descrição, JSON Schema e a função). O bot usa via function calling do Gemini; o servidor MCP
  expõe as mesmas para qualquer cliente MCP.
- **Números nunca vêm do LLM**: as métricas são SQL + aritmética em `backend/app/consumo.py`. O modelo só
  decide qual ferramenta chamar e redige a resposta a partir do JSON que ela devolve.
- **Multi-casa**: todo dado pertence a uma casa (`household_id`); um filtro no SQLAlchemy
  (`backend/app/tenant.py`) aplica a casa em toda consulta e falha fechado se ela faltar.

## Como funciona o RAG

**O problema.** Nota fiscal abrevia: `OVO BCO EXT C/30`, `OVOS VERM GDE 12UN`, `LTE DESN PIRACANJUBA 1L`.
A pessoa pergunta *"cartela de ovo"*. `LIKE '%ovo%'` pega `ACHOC OVOMALTINE` e não acha `LTE` quando
a pergunta é *"leite"*. Busca por significado resolve.

**1. Indexação (escrita)** — `backend/app/rag/index.py`

Depois de salvar uma nota, cada nome de produto novo vira um vetor de 768 números com o
`gemini-embedding-001` (task type `RETRIEVAL_DOCUMENT`) e vai para a tabela `product_embeddings`:

```sql
create table product_embeddings (
  household_id    uuid not null references households(id),
  normalized_name text not null,          -- liga com receipt_items.normalized_name
  embedding       vector(768) not null,   -- pgvector
  model           text not null,
  unique (household_id, normalized_name)
);
create index on product_embeddings using hnsw (embedding vector_cosine_ops);
```

O texto embedado leva a categoria do item (`"LTE DESN PIRACANJUBA 1L — categoria Laticínios"`),
o que dá contexto para nomes obscuros. Se o embedding falhar (cota, rede), a nota é salva mesmo
assim e `scripts/reindexar_produtos.py` completa depois.

**2. Busca (retrieve)** — a pergunta vira vetor (`RETRIEVAL_QUERY`) e o Postgres ordena pela
distância de cosseno com o operador `<=>` do pgvector, usando o índice HNSW:

```python
distance = ProductEmbedding.embedding.cosine_distance(query_vector)   # embedding <=> :q
select(ProductEmbedding.normalized_name, distance).order_by(distance).limit(8)
```

Resultados acima de uma distância máxima são descartados (calibrada com o conjunto de avaliação abaixo).

**3. Métrica (SQL)** — com os nomes encontrados, `consumo.py` calcula. Exemplo, *quanto dura*:
junta compras do mesmo dia, calcula `dias até a compra seguinte / quantidade comprada` para cada
compra e usa a **mediana** (uma compra atípica não distorce). Exige pelo menos 3 compras.

**4. Augment + generate** — a ferramenta devolve os números **e** os produtos considerados (com a
distância). O Gemini redige a resposta citando datas e mercados. Se a busca trouxe algo errado
(`OVOMALTINE` numa pergunta sobre ovo), o modelo chama a ferramenta de novo passando só as keys
certas em `nomes`: o próprio laço de function calling corrige a recuperação.

```
"quanto tempo dura uma cartela de ovo?"
  -> duracao_produto(produto="cartela de ovo")
       busca: OVO BCO EXT C 30 (0.21), OVOS VERM GDE 12UN (0.27)
       SQL:   12 compras, mediana 12 dias por unidade, próxima compra ~09/12
  <- "Uma cartela dura cerca de 12 dias (12 compras desde junho). A próxima deve ser lá pelo dia 09/12."
```

**Avaliação.** `backend/tests/rag_golden.yaml` tem ~30 produtos e 22 perguntas com os produtos
esperados. `python backend/scripts/avaliar_rag.py` mede **recall@5**, **MRR** e a distribuição de
distâncias dos acertos x não-relevantes (que orienta o limite de distância).

## Como funciona o servidor MCP

[MCP](https://modelcontextprotocol.io) é um protocolo aberto para um app de IA descobrir e chamar
ferramentas de um servidor. O cliente inicia `backend/mcp_server/server.py` como processo e conversa
por **stdio** (JSON-RPC pela entrada/saída padrão): `tools/list` devolve as ferramentas com seus
JSON Schemas, `tools/call` executa.

| Ferramenta | Para quê |
|---|---|
| `buscar_produtos` | Busca semântica: como um produto aparece nas notas |
| `gastos_periodo` | Semana ou mês: total, mercado, combustível, categorias, itens |
| `historico_produto` | Quando comprei, onde, quanto e por quanto |
| `menor_preco` | Vez mais barata, último preço e resumo por mercado |
| `duracao_produto` | Quanto dura uma unidade e a próxima compra prevista |
| `combustivel` | Preço do litro no tempo e posto mais barato |
| `carteira` | Carteira por objetivo e classe contra a política; situação das metas |
| `simular_aporte` | Onde aportar um valor, calculado pelo motor determinístico (não salva nada) |

Cada função do servidor só repassa para `app/assistente/tools.py`; a docstring vira a descrição e os
tipos viram o JSON Schema (SDK oficial `mcp` 2.x, classe `MCPServer`).

**Segurança em camadas:**
1. Todas as ferramentas são de leitura (e anotadas com `readOnlyHint`).
2. Em produção a conexão usa o usuário `mcp_leitura` (`db/mcp_leitura.sql`): só `SELECT`, só nas tabelas que as ferramentas leem (transações e sugestões salvas ficam de fora).
3. RLS no Postgres: as policies desse usuário só deixam ler as linhas de uma casa. Mesmo com bug no código, o banco não deixa escrever nem ver outra casa (há teste disso contra Postgres de verdade).
4. Transporte stdio: nada fica exposto na rede.

**Rodar com dados fictícios** (SQLite, sem banco; sem `GEMINI_API_KEY` usa um embedder falso, sem rede):

```bash
pip install -r backend/requirements-dev.txt
npx @modelcontextprotocol/inspector python backend/mcp_server/server.py --demo   # interface web para testar
claude mcp add consumo -- python backend/mcp_server/server.py --demo              # no Claude Code
```

No Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "consumo": {
      "command": "python",
      "args": ["C:/caminho/do/repo/backend/mcp_server/server.py", "--demo"]
    }
  }
}
```

Com o banco de verdade: tire o `--demo` e defina `MCP_DATABASE_URL` (usuário `mcp_leitura`),
`GEMINI_API_KEY` e, se precisar, `MCP_HOUSEHOLD_ID`.

## Decisões e limites

- **Gemini para extração, embeddings e respostas**: uma chave só, no tier gratuito do AI Studio.
  Modelos configuráveis com fallback quando um dá 429/404.
- **Embeddings no próprio Postgres** (pgvector) em vez de um banco vetorial separado: o volume é pequeno
  (centenas de produtos), a busca filtra pela casa na mesma consulta e o backup é um só.
- **Validação por soma** antes de gravar a nota: se os itens não batem com o total, o bot mostra o que leu e pergunta.
- **Combustível por texto sem IA**: regex testada; abaixo de R$ 20 o número é preço por litro, a partir disso é o total.
- **Limites honestos**: "quanto dura" só enxerga compras registradas; comparar preço só vale entre embalagens iguais.
  As duas coisas aparecem na resposta.
- Os tipos da coluna `vector` foram escritos à mão (`app/rag/vector.py`, ~40 linhas) para não puxar numpy para a função serverless.

## Rodando localmente

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt
cp .env.example .env                                   # e preencha

cd backend && python -m pytest -q                      # SQLite em memória, sem rede
docker compose up -d db                                # Postgres 16 + pgvector
TEST_DATABASE_URL=postgresql://gp:gp@localhost:5432/gastos python -m pytest -q   # roda as migrações e o pgvector de verdade

python backend/scripts/avaliar_rag.py --falso          # avaliação do RAG sem rede
python backend/scripts/dev_web.py                      # API com dados fictícios em :8000
cd web && npm install && DEV_NO_AUTH=1 npm run dev     # dashboard em :3000
```

Migrações em `db/migrations/` (rodar em ordem no Supabase; todas idempotentes). A `005_consumo_rag.sql`
só adiciona tabelas e colunas.

## Estrutura

```
backend/app/
  consumo.py              métricas (SQL + aritmética)
  fuel.py                 abastecimento: parser do texto e item de combustível da nota
  rag/vector.py           coluna vector(768) do pgvector
  rag/embeddings.py       Gemini embeddings (+ embedder falso para testes)
  rag/index.py            indexação e busca por similaridade
  assistente/tools.py     ferramentas (busca + métricas), usadas pelo bot e pelo MCP
  assistente/agent.py     laço de function calling com o Gemini
  receipt_flow.py         nota fiscal: Gemini + validação + salvar + indexar
  bot.py, web_api.py      Telegram e rotas do dashboard
  tenant.py               isolamento por casa
  invest/                 investimentos (motor de aporte determinístico)
backend/mcp_server/       servidor MCP (stdio)
backend/scripts/          avaliar_rag.py, reindexar_produtos.py, dev_web.py, ...
backend/tests/            pytest (SQLite e Postgres+pgvector)
db/migrations/            SQL do Supabase; db/mcp_leitura.sql = usuário só-leitura
web/                      Next.js (consumo, combustível, notas, carteira)
```

## Stack

Python 3.12 · FastAPI · SQLAlchemy 2 · PostgreSQL (Supabase) + pgvector · Gemini (visão, embeddings,
function calling) · MCP Python SDK 2.x · Next.js 16 + Recharts · Vercel (serverless + cron) · pytest
