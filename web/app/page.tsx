'use client'

import { useEffect, useState } from 'react'
import { supabase } from '@/lib/supabase'
import ExpenseCard from '@/components/ExpenseCard'

export default function Home() {
  const [currentTotal, setCurrentTotal] = useState(0)
  const [previousTotal, setPreviousTotal] = useState(0)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function load() {
      const now = new Date()
      const monthStart = new Date(now.getFullYear(), now.getMonth(), 1).toISOString()
      const monthEnd = new Date(now.getFullYear(), now.getMonth() + 1, 1).toISOString()
      const prevMonthStart = new Date(now.getFullYear(), now.getMonth() - 1, 1).toISOString()
      const prevMonthEnd = new Date(now.getFullYear(), now.getMonth(), 1).toISOString()

      const { data: current } = await supabase
        .from('receipts')
        .select('total_amount')
        .gte('purchased_at', monthStart)
        .lt('purchased_at', monthEnd)

      const { data: previous } = await supabase
        .from('receipts')
        .select('total_amount')
        .gte('purchased_at', prevMonthStart)
        .lt('purchased_at', prevMonthEnd)

      const currentSum = current?.reduce((acc, r) => acc + Number(r.total_amount), 0) ?? 0
      const previousSum = previous?.reduce((acc, r) => acc + Number(r.total_amount), 0) ?? 0
      setCurrentTotal(currentSum)
      setPreviousTotal(previousSum)
      setLoading(false)
    }
    load()
  }, [])

  const monthLabel = new Date().toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' })
  const delta = currentTotal - previousTotal

  return (
    <div className="space-y-6">
      {loading ? (
        <div className="rounded-2xl bg-[var(--bg-card)] p-6 text-[var(--text-muted)]">Carregando...</div>
      ) : (
        <ExpenseCard total={currentTotal} delta={delta} monthLabel={monthLabel} />
      )}
    </div>
  )
}
