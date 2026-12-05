# Fase 3 — Dashboard Web Design

## Problema

Falta o dashboard web (Fase 3 do plano). O site retorna 404 porque a pasta `web/` está vazia.

## Solução

Dashboard Next.js com 3 telas focado no módulo de **gastos**. Dados via Supabase Client (browser). Sem módulos de investimento ainda.

## Arquitetura

```
web/
├── app/
│   ├── layout.tsx         # Header + ThemeProvider (dark mode)
│   ├── page.tsx           # Tela 1: Home (dashboard principal)
│   ├── receipts/
│   │   └── page.tsx       # Tela 2: Detalhes (histórico de notas)
│   └── globals.css
├── components/
│   ├── ThemeToggle.tsx    # Toggle dark/light
│   ├── ExpenseCard.tsx    # Card de resumo (total, comparativo)
│   ├── ExpenseChart.tsx   # Gráfico de linha (evolução mensal)
│   ├── CategoryBarChart.tsx # Gráfico de barra (por categoria)
│   └── ReceiptList.tsx    # Lista de notas com itens
├── lib/
│   └── supabase.ts        # Cliente Supabase (browser-safe)
├── package.json
└── next.config.js
```

## Tecnologias

- **Next.js 14** (App Router)
- **Recharts** — gráficos
- **next-themes** — dark mode
- **@supabase/supabase-js** — dados

---

## Tela 1: Home (app/page.tsx)

### Layout

```
┌─────────────────────────────────────────────┐
│  💰 Sistema Financeiro     [🌙/☀️] Toggle   │
├─────────────────────────────────────────────┤
│  Gastos do Mês                        ◀ ▶  │
│  ┌────────────────────────────────────────┐ │
│  │  R$ 1.234,56  ▼ -12% vs mês anterior │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  Evolução Mensal (linha)                    │
│  ┌────────────────────────────────────────┐ │
│  │        /\    /\                        │ │
│  │   /\  /  \  /  \  /\                  │ │
│  │  /  \/    \/    \/  \                │ │
│  │  Jan  Fev  Mar  Abr  Mai              │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  Por Categoria (barra)        Por Mercado   │
│  ┌────────────────────┐  ┌────────────────┐ │
│  │ Supermercado  ████ │  │ Extra      ██ │ │
│  │ Padaria      ██    │  │ Pão de Aç  █  │ │
│  │ Farmácia    █      │  │ Drogaria  █   │ │
│  └────────────────────┘  └────────────────┘ │
├─────────────────────────────────────────────┤
│  [Home]  [Notas]  [Ações*]                 │
└─────────────────────────────────────────────┘
```

### Componentes

| Componente | Responsabilidade |
|---|---|
| `ExpenseCard` | Total do mês + variação % vs mês anterior |
| `ExpenseChart` | Linha: evolução mensal dos gastos (últimos 6 meses) |
| `CategoryBarChart` | Barra: top categorias (último mês) |
| `StoreBarChart` | Barra: top mercados (último mês) |
| `ThemeToggle` | Alterna dark/light mode |
| Navbar | Navegação entre telas |

### Requisitos

- Total do mês: soma de `receipts.total_amount` onde `purchased_at` no mês atual
- Comparativo: `(total_mes_atual - total_mes_anterior) / total_mes_anterior * 100`
- Filtro de mês: setas ◀ ▶ navegam entre meses
- Gráfico de linha: eixo X = meses, eixo Y = valor total
- Gráfico de barra: ordenado por valor, máximo 8 categorias/mercados
- Navbar: 3 abas (Home, Notas, Ações* disabled)

---

## Tela 2: Detalhes (app/receipts/page.tsx)

### Layout

```
┌─────────────────────────────────────────────┐
│  ← Notas Fiscais               [🌙/☀️]     │
├─────────────────────────────────────────────┤
│  Filtrar: [Todas ▾] [Julho 2024 ▾]        │
│                                             │
│  ┌────────────────────────────────────────┐ │
│  │ 🏪 Supermercado Extra - 15/07/2024    │ │
│  │ 12 itens  •  R$ 156,78  •  ✓ válido  │ │
│  │ Arroz 5kg  •  R$ 22,50               │ │
│  │ Feijão    •  R$ 8,90                  │ │
│  │ ...                                   │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  ┌────────────────────────────────────────┐ │
│  │ 🏪 Padaria São José - 12/07/2024     │ │
│  │ 3 itens  •  R$ 18,50  •  ⚠ atenção   │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  Total do período: R$ 175,28 (2 notas)     │
├─────────────────────────────────────────────┤
│  [Home]  [Notas]  [Ações*]                 │
└─────────────────────────────────────────────┘
```

### Componentes

| Componente | Responsabilidade |
|---|---|
| `ReceiptList` | Lista de receipts com `receipt_items` expandidos |
| `ReceiptCard` | Card de uma nota: loja, data, total, status, itens |
| `ReceiptFilter` | Filtro por mês/ano |

### Requisitos

- Lista de receipts ordenados por `purchased_at` DESC
- Cada card mostra: loja (`stores.name`), data, quantidade de itens, total
- Status: ✓ válido (soma bateu) ou ⚠ atenção (soma divergiu)
- Expandir card para ver itens (`receipt_items`)
- Filtro por mês/ano
- Total consolidado no rodapé da lista

---

## Tela 3: Ações (placeholder)

Apenas disabled nav tab por enquanto. "Em breve" message.

---

## Design Visual

### Paleta de Cores

**Modo Claro:**
- Background: `#FFFFFF`
- Card: `#F8F9FA`
- Texto: `#1A1A2E`
- Destaque (valores): `#3B82F6` (azul — gastos são neutros)
- Positivo: `#10B981` (verde — rendimento futuro)
- Alerta: `#F59E0B` (âmbar)

**Modo Escuro:**
- Background: `#0F172A`
- Card: `#1E293B`
- Texto: `#F1F5F9`
- Destaque: `#60A5FA`
- Positivo: `#34D399`
- Alerta: `#FBBF24`

### Tipografia

- Família: Inter (Google Fonts) ou system-ui
- Tamanhos: 12px (legenda), 14px (texto), 18px (card title), 24px (total principal)
- Peso: Regular (400) + Medium (500) + Bold (700)

### Responsividade

- Mobile-first (320px+)
- Desktop: max-width 1200px centralizado, padding 24px
- Cards empilham em mobile, lado a lado em desktop (grid)

---

## Dados do Supabase

### Queries necessárias

```typescript
// Total do mês
const { data } = await supabase
  .from('receipts')
  .select('total_amount')
  .gte('purchased_at', '2024-07-01')
  .lt('purchased_at', '2024-08-01')

// Evolução mensal (últimos 6 meses)
const { data } = await supabase
  .from('receipts')
  .select('total_amount, purchased_at')
  .order('purchased_at', { ascending: true })

// Por categoria (próximo da Fase 2 — categorize items)
const { data } = await supabase
  .from('receipt_items')
  .select('product_name, total_price')

// Lista de notas com loja
const { data } = await supabase
  .from('receipts')
  .select('*, stores(name), receipt_items(*)')
  .order('purchased_at', { ascending: false })
```

---

## Alternativas Consideradas

- **Pages Router vs App Router**: App Router é mais moderno, melhor para dark mode
- **Server Components vs Client**: Gráficos são client-only (Recharts precisa de `use client`)
- **Supabase direto vs API FastAPI**: Direto é mais simples para Fase 3, sem acoplamento com backend
