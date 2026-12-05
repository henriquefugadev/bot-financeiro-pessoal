# Dashboard web — Next.js 16

Consumo (mercado e combustível), notas fiscais e carteira do casal. Só desenha: os dados vêm do backend
(`/api/*`, FastAPI em `backend/app/web_api.py`) via rewrite do `next.config.ts`.

- Login: Supabase Auth (`lib/supabase.ts`, `proxy.ts`). O backend valida o token em toda chamada.
- Dados: `lib/api.ts` (SWR + token), tipos em `lib/types.ts`.
- Visual: tokens em `app/globals.css` (claro/escuro), fonte Manrope.

```bash
npm install
cp .env.local.example .env.local   # preencha
npm run dev
npm test && npm run build
```

Deploy: ver "Dashboard web (Fase 3)" no README da raiz.
