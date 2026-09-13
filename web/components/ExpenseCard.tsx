'use client'

interface ExpenseCardProps {
  total: number
  delta: number
  monthLabel?: string
}

export default function ExpenseCard({ total, delta, monthLabel }: ExpenseCardProps) {
  const deltaPct = total > 0 ? (delta / total) * 100 : 0
  const isPositive = delta < 0 // gasto menor que mês anterior = bom (verde)
  const isNeutral = delta === 0
  const colorClass = isNeutral
    ? 'text-gray-500 dark:text-gray-400'
    : isPositive
    ? 'text-[var(--positive)]'
    : 'text-[var(--alert)]'
  const arrow = delta > 0 ? '▲' : delta < 0 ? '▼' : '●'

  return (
    <div className="rounded-2xl bg-[var(--bg-card)] p-6 shadow-sm border border-gray-100 dark:border-gray-800">
      <h2 className="text-sm font-medium text-[var(--text-muted)]">
        Gastos {monthLabel ? `de ${monthLabel}` : 'do Mês'}
      </h2>
      <div className="mt-2 text-3xl font-bold text-[var(--text)]">
        R$ {total.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
      </div>
      <div className={`mt-1 text-sm font-medium ${colorClass}`}>
        {arrow} {Math.abs(deltaPct).toFixed(1)}% vs mês anterior
      </div>
    </div>
  )
}
