# Sistema Financeiro Pessoal

Sistema pessoal (uso individual) com dois módulos:

- **Gastos** — captura de nota fiscal via foto, extração automática via IA de visão, dashboard e chat em linguagem natural.
- **Investimentos** — acompanhamento de carteira de ações, fechamento mensal automatizado, dashboard de investimentos.

Interfaces: bot do Telegram e dashboard web (Next.js).

Ver `CLAUDE.md` para regras de negócio, stack técnica e plano de fases.

## Como rodar localmente

- `docker-compose up db` (Postgres local para dev)
- `source backend/.venv/Scripts/activate` + `uvicorn backend.app.main:app --reload` (backend FastAPI)
- Bot pode usar **polling** opcional só para teste rápido sem expor URL pública (`python -m bot` com TOKEN + polling habilitado).

## Como está em Produção

- **Serverless (Vercel)**: backend FastAPI + bot (WEBHOOK obrigatório) e dashboard Next.js no mesmo projeto ou separados.
- **Banco**: Supabase (dois projetos separados: dev/staging vs produção).
- **Imagens**: Supabase Storage (nunca disco local — funções serverless são stateless).
- **Cron mensal**: Vercel Cron Jobs (`vercel.json`).
- Fluxo real: Telegram envia mensagem → chama nosso endpoint HTTP (WEBHOOK) → processamos + chamamos Gemini + gravamos no Supabase. Não há polling contínuo em produção.
