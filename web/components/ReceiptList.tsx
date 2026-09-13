'use client'

import { useEffect, useState, useMemo } from 'react'
import { supabase } from '@/lib/supabase'
import ReceiptCard from './ReceiptCard'

export default function ReceiptList() {
  const [receipts, setReceipts] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [monthFilter, setMonthFilter] = useState<string>('') // YYYY-MM

  useEffect(() => {
    async function load() {
      const { data, error } = await supabase
        .from('receipts')
        .select('*, store:stores(name), items:receipt_items(*)')
        .order('purchased_at', { ascending: false })

      if (!error && data) {
        setReceipts(data)
      }
      setLoading(false)
    }
    load()
  }, [])

  const months = useMemo(() => {
    const set = new Set<string>()
    receipts.forEach((r) => {
      const d = new Date(r.purchased_at)
      set.add(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`)
    })
    return Array.from(set).sort((a, b) => b.localeCompare(a))
  }, [receipts])

  const filtered = useMemo(() => {
    if (!monthFilter) return receipts
    return receipts.filter((r) => {
      const d = new Date(r.purchased_at)
      const y = d.getFullYear()
      const m = String(d.getMonth() + 1).padStart(2, '0')
      return `${y}-${m}` === monthFilter
    })
  }, [receipts, monthFilter])

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <h2 className="text-xl font-bold text-[var(--text)]">Notas Fiscais</h2>
        <select
          value={monthFilter}
          onChange={(e) => setMonthFilter(e.target.value)}
          className="rounded-lg bg-[var(--bg-card)] border border-gray-200 dark:border-gray-700 px-3 py-1.5 text-sm text-[var(--text)] focus:outline-none focus:ring-2 focus:ring-[var(--primary)]"
        >
          <option value="">Todos os meses</option>
          {months.map((m) => {
            const [y, mo] = m.split('-')
            const label = new Date(Number(y), Number(mo) - 1).toLocaleDateString('pt-BR', {
              month: 'long',
              year: 'numeric',
            })
            return (
              <option key={m} value={m}>
                {label}
              </option>
            )
          })}
        </select>
      </div>

      {loading ? (
        <div className="rounded-2xl bg-[var(--bg-card)] p-6 text-[var(--text-muted)]">Carregando notas...</div>
      ) : filtered.length === 0 ? (
        <div className="rounded-2xl bg-[var(--bg-card)] p-6 text-[var(--text-muted)]">Nenhuma nota encontrada.</div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((r) => (
            <ReceiptCard
              key={r.id}
              id={r.id}
              storeName={r.store?.name || 'Loja desconhecida'}
              purchasedAt={r.purchased_at}
              totalAmount={Number(r.total_amount)}
              extractionConfirmed={!!r.extraction_confirmed}
              items={(r.items || []).map((it: any) => ({
                product_name: it.product_name,
                quantity: Number(it.quantity),
                total_price: Number(it.total_price),
              }))}
            />
          ))}
        </div>
      )}
    </div>
  )
}
