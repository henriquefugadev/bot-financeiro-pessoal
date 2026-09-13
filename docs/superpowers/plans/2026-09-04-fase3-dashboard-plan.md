# Fase 3 — Dashboard Web Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans.

**Goal:** Criar o dashboard web Next.js (3 telas) com dados do Supabase, gráficos Recharts, modo escuro.

**Architecture:** App Router, Supabase Client direto no browser, componentes React com 'use client' para gráficos.

**Tech Stack:** Next.js 14, React, TypeScript, Tailwind CSS, Recharts, @supabase/supabase-js, next-themes

---

## Global Constraints

- Design flat (sem gradientes, sem sombras pesadas)
- Paleta: neutra + verde (positivo) + azul (gastos neutros) + vermelho (alertas)
- Modo escuro desde o início
- Mobile-first, max-width 1200px
- Dados via Supabase Client (não API FastAPI)
- Sem recomendações de compra de ações nesta fase

---

### Task 1: Setup Next.js + dependências

**Arquivos:**
- Criar: `web/package.json`
- Criar: `web/next.config.js`

```json
{
  "name": "dashboard-frontend",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start"
  },
  "dependencies": {
    "next": "14.x",
    "react": "18.x",
    "react-dom": "18.x",
    "recharts": "^2.12",
    "@supabase/supabase-js": "^2.39",
    "next-themes": "^0.3"
  },
  "devDependencies": {
    "typescript": "^5.3",
    "tailwindcss": "^3.4",
    "postcss": "^8.4"
  }
}
```

- [ ] **Step 1: Criar `web/package.json`**
- [ ] **Step 2: `npm install`**
- [ ] **Step 3: Commit: `feat: setup Next.js dashboard`**

---

### Task 2: Configurar Supabase Client

**Arquivos:**
- Criar: `web/lib/supabase.ts`

```typescript
import { createClient } from '@supabase/supabase-js';

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL!;
const supabaseKey = process.env.NEXT_PUBLIC_SUPABASE_KEY!;

export const supabase = createClient(supabaseUrl, supabaseKey);
```

- [ ] **Step 1: Criar `web/lib/supabase.ts`**
- [ ] **Step 2: Configurar `.env.local` com valores do Supabase**
- [ ] **Step 3: Commit**

---

### Task 3: Layout + Dark Mode (base)

**Arquivos:**
- Criar: `web/app/layout.tsx`
- Criar: `web/app/globals.css`
- Criar: `web/components/ThemeToggle.tsx`

```tsx
// web/app/layout.tsx
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html suppressHydrationWarning>
      <body className="min-h-screen bg-white dark:bg-[#0F172A] text-[#1A1A2E] dark:text-[#F1F5F9] font-sans antialiased">
        <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
```

- [ ] **Step 1: Criar layout**
- [ ] **Step 2: Criar ThemeToggle**
- [ ] **Step 3: Configurar Tailwind + CSS variables para dark**
- [ ] **Step 4: Commit**

---

### Task 4: Tela Home (app/page.tsx) — parte 1 (cards)

**Arquivos:**
- Criar: `web/app/page.tsx`
- Criar: `web/components/ExpenseCard.tsx`

Expõe: total do mês + variação %

```tsx
// ExpenseCard — recebe total e variação
export default function ExpenseCard({ total, delta }: { total: number; delta: number }) {
  const deltaPct = (delta / total) * 100;
  return (
    <div className="rounded-2xl bg-[#F8F9FA] dark:bg-[#1E293B] p-6 shadow-sm">
      <h2 className="text-sm font-medium text-gray-500 dark:text-gray-400">Gastos do Mês</h2>
      <div className="mt-2 text-3xl font-bold">R$ {total.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}</div>
      <div className={deltaPct < 0 ? 'text-green-600' : 'text-red-500'}>
        {deltaPct.toFixed(1)}% vs mês anterior
      </div>
    </div>
  );
}
```

- [ ] **Step 1: Componente ExpenseCard**
- [ ] **Step 2: Page Home com dados do Supabase**
- [ ] **Step 3: Commit**

---

### Task 5: Tela Home — parte 2 (gráficos)

**Arquivos:**
- Criar: `web/components/ExpenseChart.tsx`
- Criar: `web/components/CategoryBarChart.tsx`

```tsx
// ExpenseChart — linha mensal
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';
export default function ExpenseChart({ data }: { data: { month: string; value: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={250}>
      <LineChart data={data}>
        <XAxis dataKey="month" />
        <YAxis />
        <Tooltip />
        <Line type="monotone" dataKey="value" stroke="#3B82F6" strokeWidth={2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 1: Graph line**
- [ ] **Step 2: Graph bar (category)**
- [ ] **Step 3: Integrar na Home**
- [ ] **Step 4: Commit**

---

### Task 6: Tela Notas (app/receipts/page.tsx)

**Arquivos:**
- Criar: `web/app/receipts/page.tsx`
- Criar: `web/components/ReceiptCard.tsx`
- Criar: `web/components/ReceiptList.tsx`

- [ ] **Step 1: Consulta Supabase para receipts + stores + items**
- [ ] **Step 2: Componente ReceiptCard**
- [ ] **Step 3: Lista + filtro**
- [ ] **Step 4: Commit**

---

### Task 7: Navbar + Navegação entre telas

**Arquivos:**
- Criar: `web/components/Navbar.tsx`

- [ ] **Step 1: Navbar com links Home / Notas / Ações**
- [ ] **Step 2: Integrar em layout**
- [ ] **Step 3: Commit**

---

### Task 8: Deploy no Vercel

**Arquivos:**
- Modificar: `vercel.json` (adicionar build do web)

- [ ] **Step 1: Configurar `vercel.json` para build do `web/`**
- [ ] **Step 2: Push para GitHub**
- [ ] **Step 3: Deploy via `npx vercel --prod`**

---

## Sumário de Arquivos Criados

```
web/
├── package.json
├── next.config.js
├── lib/supabase.ts
├── components/
│   ├── ThemeToggle.tsx
│   ├── ExpenseCard.tsx
│   ├── ExpenseChart.tsx
│   ├── CategoryBarChart.tsx
│   ├── ReceiptCard.tsx
│   ├── ReceiptList.tsx
│   └── Navbar.tsx
├── app/
│   ├── layout.tsx
│   ├── globals.css
│   ├── page.tsx
│   └── receipts/page.tsx
```
