# Fase 3 — Dashboard web — plano

Design: `docs/2026-10-25-fase3-dashboard-design.md`. Cada passo: teste falhando → código → teste
passando → commit. Testes: `backend/.venv/Scripts/python.exe -m pytest -q backend/tests`.

## Backend

1. **Migração 003 + models** — `db/migrations/003_fluxo_caixa.sql` (idempotente), `CashEntry`,
   `CashRecurring`, `Receipt.category`, `PendingReceipt.chat_id` nullable; `conftest` com as
   tabelas novas. Teste: criar/ler lançamento e fixo.
2. **`app/cashflow.py`** — categorias (sugestões, normalização), `materialize_recurring(month)`,
   `month_flow(month)`, `category_detail`, `history(n)`, CRUD de lançamentos/fixos, soft delete de
   gerados. Testes: soma entrou/saiu/sobrou com notas + lançamentos; fixo gerado 1× por mês;
   excluído não volta; fixo com fim/pausa; mês anterior; fuso.
3. **`app/spending.py`** — gasto por mercado, produtos do mês com busca, histórico de produto
   (normalizado). Testes com as fixtures de nota.
4. **`app/web_auth.py`** — `SupabaseAuth.verify(token)` via `/auth/v1/user` (httpx, cache TTL),
   `WEB_ALLOWED_EMAILS` no `Settings`; dependência FastAPI `current_user`. Testes: sem token 401,
   token inválido 401, e-mail fora da lista 403, cache.
5. **`app/receipt_flow.py`** — extrai do `BotService` o miolo do processamento (prepara imagem,
   Gemini, validação, duplicata, upload, salvar/pendente, resolver pendência) pra o bot e o site
   usarem o mesmo código; bot continua passando nos testes atuais. `delete_receipt` (banco +
   Storage, falha no Storage não impede). `ReceiptStorage.delete`.
6. **`app/invest/web.py`** — `portfolio_view()` e `goals_view()` em dict, reaproveitando
   `policy_dict_from_db`/`load_policy`/`months_until`/`required_monthly` (mesmos números do bot).
7. **`app/web_api.py`** — `APIRouter(prefix="/api")` com as rotas do design, incluído em
   `main.py`. Testes com `TestClient` + auth sobrescrita.
8. **Bot** — `/gasto`, `/entrada`, botão "Desfazer", `/ajuda`. Testes no estilo de `test_bot.py`.
9. **`vercel.json`** — rota `/api/(.*)` → `api/index.py`; `.env.example` com `WEB_ALLOWED_EMAILS`.

## Web (`web/`, refeito)

10. Next 16 (App Router, TypeScript), Tailwind 4, `@supabase/ssr`, Recharts, SWR, Vitest.
    `lib/format.ts` (R$, mês, %), `lib/month.ts` com testes. `next.config` com rewrite `/api`.
11. Login + middleware + layout (barra inferior/lateral, tema claro/escuro).
12. Caixa (home), categoria, produto, lançar/editar (sheet), gastos fixos.
13. Notas (lista, detalhe, excluir, categoria) e envio de nota com redução de imagem e tela de
    pendência.
14. Carteira e metas.
15. `npm run build` + `npm test` limpos; teste manual local contra o backend local.

## Deploy (passos do Henrique, documentados no README)

16. SQL Editor do Supabase: rodar `003_fluxo_caixa.sql`.
17. Supabase Auth: desligar cadastro público, criar os dois usuários, Site URL = domínio do site.
18. Vercel do bot: `WEB_ALLOWED_EMAILS`; push → `/health` e webhook ok.
19. Vercel novo projeto: mesmo repo, Root Directory `web`, env `NEXT_PUBLIC_SUPABASE_URL`,
    `NEXT_PUBLIC_SUPABASE_ANON_KEY` (publishable), `BACKEND_URL`.
