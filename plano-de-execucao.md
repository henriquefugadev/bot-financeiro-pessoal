# Plano de Execução — Sistema de Gastos e Ações

> **v2 — atualizado para arquitetura serverless** (Vercel + webhook + Supabase Storage + Vercel Cron, sem VPS). Reflete a seção "Hospedagem e deploy" já incorporada ao `CLAUDE.md`.

Cada etapa tem:

- **O prompt** pra colar no Claude Code
- <span style="color:#c0392b">🔴 **SUA PARTE**</span> — o que você faz manualmente antes de seguir pra próxima etapa

Regra de ouro continua: **não pule etapas, não peça a próxima sem validar a anterior.**

---

## Fase 0 — Setup do projeto

### Etapa 0.1 — Estrutura inicial do repositório

**Prompt:**
```
Crie a estrutura inicial do repositório conforme o CLAUDE.md: pastas bot/, backend/, web/,
com README.md raiz. Configure o backend/ como um projeto FastAPI com venv, estruturado
para deploy zero-config no Vercel (Python runtime) — confirme que o app FastAPI é
exportado de um jeito compatível (variável app importável, requirements.txt na raiz de
backend/). Inclua um endpoint GET /health retornando {"status": "ok"}. Configure também
um docker-compose.yml com um serviço Postgres, usado exclusivamente para desenvolvimento
local (não reflete produção).
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Criar o repositório no GitHub e clonar localmente
- Colocar `CLAUDE.md` na raiz do repo
- Rodar `docker-compose up -d` e confirmar Postgres local sem erro
- Rodar o backend localmente (`uvicorn` ou similar) e confirmar `GET /health`

---

### Etapa 0.2 — Contas e chaves de API

Sem prompt de código — burocracia sua.

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Criar bot no Telegram via **@BotFather** (`/newbot`), guardar o token
- Criar API key do **Gemini** no Google AI Studio — **sem habilitar billing**
- Criar conta no **Vercel** (pode logar com GitHub direto)
- Criar **dois projetos no Supabase**: `gastos-dev` e `gastos-prod` — guardar as duas connection strings do Postgres
- Em cada projeto Supabase, criar um **bucket no Supabase Storage** (ex: `receipts`) pra guardar as fotos das notas — lembrando que funções serverless não guardam arquivo em disco entre execuções
- Criar API key da **Claude** em console.anthropic.com
- Guardar tudo num `.env` local (confirmar que está no `.gitignore`)

---

### Etapa 0.3 — Primeiro deploy vazio no Vercel

**Prompt:**
```
Adicione a configuração mínima necessária (vercel.json se preciso) para o backend/ ser
deployado no Vercel como Python Function. Não adicione lógica nova — o objetivo é só
confirmar que o GET /health responde em produção.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Conectar o repositório do GitHub ao Vercel (import project)
- Configurar as variáveis de ambiente no Vercel apontando pro projeto `gastos-dev` do Supabase (ambiente de Preview) — produção (`gastos-prod`) fica pra quando você tiver confiança, não configura ainda
- Acessar a URL pública gerada pelo Vercel e confirmar que `/health` responde
- Guardar essa URL — vai precisar dela pra configurar o webhook do bot na próxima fase

---

### Etapa 0.4 — Ping anti-pausa do Supabase

**Prompt:**
```
Implemente um endpoint GET /cron/keep-alive que apenas faz uma query simples e barata
no Postgres (ex: SELECT 1) e retorna {"status": "alive"}. Adicione uma entrada no
vercel.json chamando esse endpoint uma vez por dia via Vercel Cron. O objetivo é
manter o projeto Supabase ativo, já que o free tier pausa automaticamente projetos sem
nenhuma requisição ao banco por 7 dias seguidos.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Depois do deploy, esperar o primeiro disparo do cron (ou testar manualmente chamando a URL) e conferir no painel do Vercel (aba de Cron Jobs / Logs) que a execução aconteceu sem erro
- Configurar isso pros dois projetos que forem ficando ativos ao longo do tempo (`gastos-dev` agora, `gastos-prod` quando migrar)

---

## Fase 1 — Captura + banco

### Etapa 1.1 — Modelagem do banco

**Prompt:**
```
Implemente as migrations conforme o schema do CLAUDE.md (stores, receipts,
receipt_items, assets, transactions) usando Alembic. A migration deve rodar tanto
contra o Postgres local do docker-compose quanto contra o Supabase (a string de
conexão vem de variável de ambiente, sem hardcode).
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Rodar a migration local (Docker) primeiro e conferir as tabelas
- Rodar a mesma migration contra o **Supabase `gastos-dev`** e conferir lá também — esse é o banco que vai ser usado quando testar o bot de verdade via webhook

---

### Etapa 1.2 — Bot do Telegram em modo webhook

**Prompt:**
```
Implemente o bot em bot/ (ou como parte do backend, já que ambos rodam juntos no
Vercel) usando modo WEBHOOK, não polling:
- Um endpoint POST /telegram/webhook que recebe as atualizações que o Telegram envia
- Handler de /start respondendo mensagem de boas-vindas
- Handler de foto: por enquanto, apenas confirma "Foto recebida" sem processar ainda,
  mas já deve comprimir a imagem antes de subir (redimensionar para no máximo ~1500px
  de largura, reexportar como JPEG qualidade ~80%, usando Pillow ou biblioteca
  equivalente) e então fazer upload da versão comprimida para o bucket do Supabase
  Storage (não salvar em disco local, já que a função é stateless) e guardar a URL
  retornada. Isso reduz o tamanho médio do arquivo de alguns MB para algumas centenas
  de KB, o que importa porque o free tier do Supabase Storage tem só 1 GB.
Crie também um pequeno script (pode ser um comando separado, não precisa ser endpoint)
para registrar o webhook no Telegram via chamada à API setWebhook, apontando para a
URL pública do Vercel.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Fazer deploy dessa versão no Vercel (push pro repo já dispara deploy automático)
- Rodar o script/comando de `setWebhook` apontando pra URL do deploy (ex: `https://seu-projeto.vercel.app/telegram/webhook`)
- Mandar `/start` pelo Telegram de verdade e confirmar resposta
- Mandar uma foto qualquer e confirmar que ela aparece no bucket do Supabase Storage — comparar o tamanho do arquivo original (no seu celular) com o tamanho salvo no bucket, pra confirmar que a compressão está funcionando de verdade
- *Dica pra não precisar fazer deploy a cada teste pequeno*: se quiser um ciclo mais rápido pra essa etapa específica, pode rodar localmente com **ngrok** (ou Cloudflare Tunnel) criando uma URL pública temporária apontando pro seu `localhost`, registrar essa URL como webhook enquanto testa, e trocar pra URL do Vercel quando for validar de verdade. Isso é opcional — só serve pra agilizar sua iteração, não é obrigatório

---

### Etapa 1.3 — Integração com Gemini para extração

**Prompt:**
```
Crie services/receipt_extractor.py que recebe a URL/bytes de uma imagem (vinda do
Supabase Storage) e chama a API do Gemini (modelo Flash) pedindo extração estruturada
em JSON: {store_name, cnpj, purchased_at, items: [{name, quantity, unit_price,
total_price}], total_amount}. Trate resposta fora do formato esperado e valide o
schema antes de seguir.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Separar 3-5 notas fiscais reais, fotografadas em condições normais
- Testar o serviço contra essas fotos (script de teste local é suficiente aqui, não precisa passar pelo bot ainda) e comparar o JSON extraído com a nota real
- Anotar os tipos de erro que aparecerem, pra calibrar a tolerância da validação na próxima etapa

---

### Etapa 1.4 — Validação por soma + persistência

**Prompt:**
```
Implemente o endpoint POST /receipts que recebe a URL da imagem já no Supabase Storage,
chama o receipt_extractor, e:
1. Soma os total_price dos items extraídos e compara com total_amount (tolerância R$0,05)
2. Se bater: persiste store (upsert por CNPJ/nome), receipt (com image_path apontando
   pro Storage) e receipt_items, marcando extraction_confirmed=true
3. Se não bater: retorna os dados extraídos com needs_confirmation=true, sem persistir
Adicione testes cobrindo os dois casos.
```

**Prompt seguinte (conectar webhook ao backend):**
```
Atualize o handler de foto do webhook para: após subir a imagem pro Storage, chamar
POST /receipts, e responder no Telegram:
- Se salvou direto: resumo (mercado, total, quantidade de itens)
- Se precisa confirmação: lista os itens e o total, com botões inline "Confirmar" /
  "Corrigir manualmente". Ao confirmar, chame endpoint que força a persistência.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Deploy no Vercel, testar as mesmas notas de teste pelo bot real, ponta a ponta
- Conferir no Supabase (banco `gastos-dev` e bucket de Storage) que tudo foi gravado certo
- Forçar o caso de "não bateu a soma" e conferir o fluxo de confirmação
- **Critério de saída da Fase 1**: usar o bot de verdade por 1-2 semanas nas compras reais. Se a taxa de acerto estiver ruim, ajustar o prompt de extração antes de avançar

---

## Fase 2 — Chat com IA sobre gastos

### Etapa 2.1 — Function calling básico

**Prompt:**
```
Implemente POST /chat usando a API da Claude com function calling, com as funções:
get_total_spent(start_date, end_date, store_name=None), get_spending_by_store(...),
get_spending_by_product(...), compare_product_prices(product_name) — todas consultando
o Postgres. Orquestre: pergunta -> Claude decide function -> executa -> devolve
resultado -> resposta final em linguagem natural.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Testar perguntas variadas via curl/Postman contra o endpoint deployado
- Anotar perguntas mal respondidas pra recalibrar prompt/functions

---

### Etapa 2.2 — Chat conectado ao webhook do Telegram

**Prompt:**
```
No handler do webhook, trate qualquer mensagem de texto (fora de comando) como
pergunta, chamando POST /chat. Mantenha histórico recente (~5 trocas) por usuário —
como a função é stateless, salve esse histórico curto no Postgres (uma tabela simples
chat_history), não em memória do processo.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Usar o chat pelo Telegram no dia a dia por alguns dias
- **Critério de saída da Fase 2**: responder sozinho, sem abrir o banco manualmente, as perguntas básicas de gasto do mês

---

## Fase 3 — Dashboard web

### Etapa 3.1 — Setup do Next.js

**Prompt:**
```
Crie o projeto Next.js em web/ (App Router, TypeScript, Tailwind), configurado pra
deploy no Vercel (mesmo provedor do backend). Aplique a paleta e tipografia da seção
"Decisões de design" do CLAUDE.md, com modo escuro desde o início.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Rodar local (`npm run dev`) e testar
- Fazer o deploy no Vercel (mesmo projeto do backend, como monorepo, ou projeto separado — sua escolha) e confirmar que abre em produção

---

### Etapa 3.2 — Endpoints de leitura para o dashboard

**Prompt:**
```
Crie endpoints GET otimizados: /dashboard/summary?month=YYYY-MM,
/dashboard/spending-over-time?months=6, /receipts?page=&limit= (retornando também a
URL da imagem no Supabase Storage pra cada nota).
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Testar os endpoints com seus dados reais já acumulados

---

### Etapa 3.3 — Telas do dashboard

**Prompt:**
```
Implemente Home (cards de resumo + gráfico de linha de evolução + gráfico de barra de
top mercados/produtos) e Histórico (lista paginada de notas com detalhe expansível,
incluindo a foto original vinda do Storage). Siga a seção de design do CLAUDE.md:
mobile-first, sem poluição visual, gráficos de linha/barra.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Navegar pelo celular e checar usabilidade
- **Critério de saída da Fase 3**: usar o dashboard real por uma semana, complementando o chat

---

## Fase 4 — Módulo de ações

### Etapa 4.1 — Registro manual de transações

**Prompt:**
```
Implemente CRUD para assets e transactions no backend. Adicione ao webhook do bot a
capacidade de interpretar frases como "comprei 10 PETR4 a 38,50 hoje" via function
calling, sempre confirmando antes de gravar.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Cadastrar transações reais (ou parte, pra teste) via Telegram
- Conferir no banco

---

### Etapa 4.2 — Integração com brapi.dev

**Prompt:**
```
Crie services/brapi_client.py para cotações via brapi.dev. Implemente GET
/portfolio/current retornando, por ativo: quantidade, preço médio, cotação atual,
rendimento (% e R$).
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Criar conta/chave no brapi.dev se necessário
- Conferir os números contra um cálculo manual, pra pelo menos um ativo

---

### Etapa 4.3 — Fechamento mensal via Vercel Cron

**Prompt:**
```
Implemente um endpoint GET /cron/monthly-closing protegido por um header de
autorização (comparando com uma variável de ambiente CRON_SECRET, para que só o
próprio Vercel Cron consiga chamá-lo). A lógica:
1. Verifica se hoje é o último dia do mês — se não for, retorna sem fazer nada
2. Calcula rendimento por ativo e da carteira consolidada no mês
3. Compara com CDI e Ibovespa do período (buscar via API pública, ex: Banco Central
   para o CDI)
4. Analisa concentração da carteira
5. Monta um resumo e envia via Telegram (chamando a API do bot diretamente, já que
   não tem webhook envolvido aqui — é o backend chamando o Telegram, não o contrário)
Adicione ao vercel.json uma entrada de cron chamando esse endpoint uma vez por dia
(cadência mínima permitida no plano gratuito), com o header de autorização configurado
nas variáveis de ambiente do projeto.
Lembre-se: nunca recomendar compra de forma categórica, só apresentar dados e pontos
de atenção, conforme o CLAUDE.md.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Gerar um valor aleatório forte pro `CRON_SECRET` e configurar no Vercel
- Testar o endpoint manualmente (chamando com o header correto) antes de confiar no agendamento automático
- Ler o relatório gerado com atenção — confirmar que a linguagem não soa como recomendação de compra
- Esperar o fechamento real de um mês pra validar o fluxo ponta a ponta pelo Cron de verdade

---

### Etapa 4.4 — Dashboard de carteira

**Prompt:**
```
Adicione ao dashboard web uma seção de investimentos: gráfico de composição da
carteira (exceção aceitável pra usar pizza, já que é % de composição), evolução
patrimonial ao longo do tempo, e tabela de rendimento por ativo.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- **Critério de saída da Fase 4**: passar por um ciclo completo de fechamento mensal automático (via Cron de verdade, não teste manual) sem precisar mexer em nada

---

## Fase 5 — Expansão (só depois de tudo validado por pelo menos um mês de uso real)

Nenhuma dessas ideias tem ordem obrigatória entre si — escolha pela dor que estiver sentindo primeiro no uso real.

### 5.1 — Chat embutido no dashboard web

**Prompt:**
```
Adicione um chat embutido no dashboard web, reaproveitando o endpoint POST /chat já
existente, para não depender só do Telegram para perguntas.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Usar por um tempo e comparar se prefere perguntar pelo dashboard ou pelo Telegram no dia a dia — não é obrigatório manter os dois se um deles não pegar uso

---

### 5.2 — QR code da NFC-e como validação cruzada (só se a extração via Gemini estiver falhando muito)

**Prompt:**
```
Avalie a taxa de erro acumulada da extração via Gemini nos últimos N meses (baseado em
quantas notas precisaram de needs_confirmation ou correção manual). Se a taxa estiver
acima de X%, implemente um parser de QR code de NFC-e como fonte secundária de
validação cruzada, conforme discutido no CLAUDE.md — ler a URL do QR code, fazer scraping
do HTML da SEFAZ do seu estado, e comparar os itens extraídos com os do Gemini antes de
decidir se precisa de confirmação manual.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Levantar esse número (taxa de erro) antes de pedir esse prompt — sem o dado real, o Claude Code vai ter que assumir um número, o que não ajuda
- Definir seu próprio limite de tolerância (ex: acima de 10% de correção manual já incomoda?) antes de decidir se vale o esforço

---

### 5.3 — Arquivamento de fotos antigas no Google Drive

Fica relevante quando o uso do Supabase Storage (1 GB no free tier) começar a se aproximar do limite — com compressão de imagem já implementada na Fase 1, isso deve demorar bastante, mas vale ter o plano pronto.

**Prompt:**
```
Implemente uma rotina agendada (via Vercel Cron, endpoint protegido por CRON_SECRET
igual ao do fechamento mensal) que roda periodicamente (ex: mensalmente) e:
1. Busca receipts com mais de N meses (parametrizável) que ainda têm image_path
   apontando pro Supabase Storage
2. Faz upload da imagem para uma pasta no Google Drive via API do Drive (usando uma
   conta de serviço do Google), organizada por ano/mês
3. Atualiza o image_path do receipt no banco para o link do Drive
4. Deleta o arquivo original do bucket do Supabase Storage
Importante: os dados estruturados (receipt_items, valores, etc.) nunca são apagados —
só a imagem original migra de lugar. Adicione logs claros de quantos arquivos foram
migrados e quanto espaço foi liberado no Storage a cada execução.
```

<span style="color:#c0392b">🔴 **SUA PARTE:**</span>
- Criar uma conta de serviço no Google Cloud com acesso à API do Google Drive, gerar as credenciais e configurar como variável de ambiente no Vercel
- Criar (ou escolher) a pasta do Drive onde as fotos arquivadas vão ficar
- Rodar manualmente a primeira vez, com um N pequeno de teste, e conferir que as fotos aparecem certinho no Drive e que os links no banco foram atualizados antes de deixar rodando automático
- Acompanhar o espaço usado no Supabase Storage depois de algumas execuções, pra confirmar que está realmente liberando espaço

---

<span style="color:#c0392b">🔴 **SUA PARTE (geral da Fase 5):**</span>
- Antes de pedir qualquer coisa dessa fase, revisitar os critérios de saída das fases anteriores no uso real (não só no dia em que testou)
- Se tudo estiver estável, considerar apontar o Vercel e o `.env` de produção pro Supabase `gastos-prod`, migrando do ambiente de dev pro definitivo
