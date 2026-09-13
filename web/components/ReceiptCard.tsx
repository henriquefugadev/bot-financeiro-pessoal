'use client'

interface ReceiptItem {
  product_name: string
  quantity: number
  total_price: number
}

interface ReceiptCardProps {
  id: string
  storeName: string
  purchasedAt: string
  totalAmount: number
  extractionConfirmed: boolean
  items: ReceiptItem[]
}

export default function ReceiptCard({
  storeName,
  purchasedAt,
  totalAmount,
  extractionConfirmed,
  items,
}: ReceiptCardProps) {
  const date = new Date(purchasedAt)
  const dateStr = date.toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  })
  const statusLabel = extractionConfirmed ? 'Válido' : 'Atenção'
  const statusClass = extractionConfirmed
    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
    : 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300'

  return (
    <div className="rounded-2xl bg-[var(--bg-card)] p-5 shadow-sm border border-gray-100 dark:border-gray-800 transition-colors">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-lg font-semibold text-[var(--text)] leading-tight">{storeName}</h3>
          <p className="text-sm text-[var(--text-muted)] mt-1">{dateStr}</p>
        </div>
        <span
          className={`shrink-0 text-xs font-semibold px-2.5 py-1 rounded-full ${statusClass}`}
        >
          {statusLabel}
        </span>
      </div>

      <div className="mt-3 text-2xl font-bold text-[var(--text)]">
        R$ {totalAmount.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
      </div>

      <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-800">
        <p className="text-xs font-medium text-[var(--text-muted)] uppercase tracking-wide mb-2">
          Itens ({items.length})
        </p>
        <ul className="space-y-1.5">
          {items.map((it, i) => (
            <li key={i} className="flex justify-between text-sm">
              <span className="text-[var(--text)] truncate max-w-[70%]">{it.product_name}</span>
              <span className="text-[var(--text-muted)] shrink-0 ml-2">
                {it.quantity}x R$ {it.total_price.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
