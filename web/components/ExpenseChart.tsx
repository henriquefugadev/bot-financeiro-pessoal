'use client'

import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'

interface DataPoint {
  month: string
  value: number
}

interface ExpenseChartProps {
  data: DataPoint[]
}

export default function ExpenseChart({ data }: ExpenseChartProps) {
  return (
    <div className="rounded-2xl bg-[var(--bg-card)] p-6 shadow-sm border border-gray-100 dark:border-gray-800">
      <h3 className="text-base font-semibold text-[var(--text)] mb-4">Evolução mensal</h3>
      <ResponsiveContainer width="100%" height={240}>
        <LineChart data={data} margin={{ top: 5, right: 10, left: -10, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E5E7EB" />
          <XAxis dataKey="month" tick={{ fontSize: 12, fill: '#6B7280' }} axisLine={{ stroke: '#E5E7EB' }} />
          <YAxis tick={{ fontSize: 12, fill: '#6B7280' }} axisLine={{ stroke: '#E5E7EB' }} tickFormatter={(v: number) => `R$ ${v}`} />
          <Tooltip
            formatter={(value: number) => [`R$ ${value.toFixed(2)}`, 'Gasto']}
            contentStyle={{ borderRadius: '8px', border: 'none', boxShadow: '0 4px 6px rgba(0,0,0,0.1)' }}
          />
          <Line
            type="monotone"
            dataKey="value"
            stroke="#3B82F6"
            strokeWidth={2}
            dot={{ r: 4, fill: '#3B82F6', strokeWidth: 2, stroke: '#fff' }}
            activeDot={{ r: 6 }}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
