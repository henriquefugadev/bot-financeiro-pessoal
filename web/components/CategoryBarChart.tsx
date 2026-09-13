'use client'

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'

interface CategoryData {
  category: string
  value: number
}

interface CategoryBarChartProps {
  data: CategoryData[]
}

export default function CategoryBarChart({ data }: CategoryBarChartProps) {
  return (
    <div className="rounded-2xl bg-[var(--bg-card)] p-6 shadow-sm border border-gray-100 dark:border-gray-800">
      <h3 className="text-base font-semibold text-[var(--text)] mb-4">Por categoria</h3>
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={data} margin={{ top: 5, right: 10, left: -10, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" />
          <XAxis dataKey="category" tick={{ fontSize: 11, fill: '#6B7280' }} axisLine={{ stroke: '#E5E7EB' }} />
          <YAxis tick={{ fontSize: 12, fill: '#6B7280' }} axisLine={{ stroke: '#E5E7EB' }} tickFormatter={(v: number) => `R$ ${v}`} />
          <Tooltip
            formatter={(value: number) => [`R$ ${value.toFixed(2)}`, 'Gasto']}
            contentStyle={{ borderRadius: '8px', border: 'none', boxShadow: '0 4px 6px rgba(0,0,0,0.1)' }}
          />
          <Bar dataKey="value" fill="#10B981" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
