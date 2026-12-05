"use client";

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { num, shortDate } from "@/lib/format";

/** Preço do litro ao longo do tempo (um ponto por abastecimento). */
export default function FuelChart({ data }: { data: { date: string; price_per_liter: string; station: string }[] }) {
  const rows = data.map((d) => ({ d: shortDate(d.date), preco: num(d.price_per_liter), posto: d.station }));
  const fmt = (v: number) => `R$ ${v.toFixed(3).replace(".", ",")}`;
  return (
    <div className="h-56 w-full">
      <ResponsiveContainer>
        <LineChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--line)" vertical={false} />
          <XAxis dataKey="d" tickLine={false} axisLine={false} tick={{ fill: "var(--muted)", fontSize: 12 }} minTickGap={24} />
          <YAxis width={64} tickLine={false} axisLine={false} domain={["dataMin - 0.1", "dataMax + 0.1"]}
            tick={{ fill: "var(--muted)", fontSize: 12 }} tickFormatter={(v: number) => v.toFixed(2).replace(".", ",")} />
          <Tooltip
            formatter={(v, _n, item) => [fmt(Number(v)), item?.payload?.posto ?? "Preço/L"]}
            contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 8, color: "var(--ink)" }}
          />
          <Line type="monotone" dataKey="preco" name="Preço do litro" stroke="var(--pen)" strokeWidth={2.5} dot={{ r: 3 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
