"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Card, Empty, ErrorBox, Row, SectionTitle, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { brl, longDate, num, qty, today } from "@/lib/format";
import type { Consumo, Period } from "@/lib/types";

/** "2026-12-05" + n dias, sem fuso (a data é local). */
function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + n));
  return dt.toISOString().slice(0, 10);
}

function Change({ now, before }: { now: string; before: string }) {
  if (!num(before)) return <span className="text-sm text-muted">sem gastos no período anterior</span>;
  const diff = num(now) - num(before);
  const p = Math.round((diff / num(before)) * 100);
  if (diff === 0) return <span className="text-sm text-muted">igual ao período anterior</span>;
  return (
    <span className={`text-sm ${diff < 0 ? "text-gain" : "text-muted"}`}>
      {brl(Math.abs(diff))} ({Math.abs(p)}%) {diff > 0 ? "a mais" : "a menos"} que o período anterior
    </span>
  );
}

export default function ConsumoView({ p, d }: { p?: string; d?: string }) {
  const router = useRouter();
  const period: Period = p === "semana" ? "semana" : "mes";
  const ref = d && /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : today();
  const { data, error, mutate } = useApi<Consumo>(`/api/consumo?period=${period}&ref=${ref}`);
  const go = (np: Period, nd: string) => router.push(`/?p=${np}&d=${nd}`);
  const isCurrent = data ? data.end >= today() : true;
  const maxCat = Math.max(1, ...(data?.by_item_category.map((c) => num(c.total)) ?? [1]));

  return (
    <>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="grid grid-cols-2 gap-1 rounded-control border border-line bg-surface p-1" role="radiogroup" aria-label="Período">
          {(["semana", "mes"] as Period[]).map((k) => (
            <button key={k} role="radio" aria-checked={period === k} onClick={() => go(k, ref)}
              className={`rounded-[6px] px-4 py-1.5 ${period === k ? "bg-pen-soft font-semibold" : "text-muted"}`}>
              {k === "semana" ? "Semana" : "Mês"}
            </button>
          ))}
        </div>
        {data && (
          <div className="flex items-center gap-2">
            <button className="rounded-control px-2 py-1 text-muted hover:text-ink" aria-label="Período anterior"
              onClick={() => go(period, addDays(data.start, -1))}>‹</button>
            <span className="text-sm">{longDate(data.start)} a {longDate(data.end)}</span>
            <button className="rounded-control px-2 py-1 text-muted hover:text-ink disabled:opacity-30" aria-label="Próximo período"
              disabled={isCurrent} onClick={() => go(period, addDays(data.end, 1))}>›</button>
          </div>
        )}
      </div>

      {error && <ErrorBox error={error} retry={() => mutate()} />}
      {!data && !error && <Skeleton lines={5} />}

      {data && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div>
            <Card className="p-5">
              <p className="text-muted">Gasto {period === "semana" ? "na semana" : "no mês"}</p>
              <p className="mt-1 text-4xl font-semibold">{brl(data.total)}</p>
              <div className="mt-2"><Change now={data.total} before={data.previous.total} /></div>
              <div className="mt-4 grid grid-cols-2 divide-x divide-line border-t border-line pt-3">
                <div className="pr-3">
                  <p className="text-sm text-muted">Mercado</p>
                  <p className="font-semibold">{brl(data.mercado)}</p>
                  <p className="text-sm text-muted">{data.receipts_count} {data.receipts_count === 1 ? "nota" : "notas"}</p>
                </div>
                <Link href="/combustivel" className="pl-3">
                  <p className="text-sm text-muted">Combustível</p>
                  <p className="font-semibold">{brl(data.combustivel)}</p>
                  <p className="text-sm text-muted">{qty(data.fuel_liters)} L em {data.fuel_fillups} abastec.</p>
                </Link>
              </div>
            </Card>

            <SectionTitle>Mercado por categoria</SectionTitle>
            <Card>
              {data.by_item_category.length === 0 && <Empty>Nenhuma nota de mercado no período.</Empty>}
              {data.by_item_category.map((c) => (
                <Row key={c.category} left={c.category} right={brl(c.total)}
                  bar={{ value: num(c.total) / maxCat, tone: "pen" }} />
              ))}
            </Card>
          </div>

          <div>
            <SectionTitle>Itens que mais pesaram</SectionTitle>
            <Card>
              {data.top_items.length === 0 && <Empty>Nada por aqui ainda. Mande a foto de uma nota pelo bot.</Empty>}
              {data.top_items.map((i) => (
                <Row key={i.key} href={`/produto?key=${encodeURIComponent(i.key)}`} left={i.name}
                  sub={`${qty(i.quantity)} ${(i.unit || "un").toLowerCase()} em ${i.count} ${i.count === 1 ? "compra" : "compras"}`}
                  right={brl(i.total)} />
              ))}
            </Card>
            <p className="mt-3 px-1 text-sm text-muted">
              Pergunte no Telegram: <i>quanto tempo dura uma cartela de ovo?</i> ou <i>onde o café saiu mais barato?</i>
            </p>
          </div>
        </div>
      )}
    </>
  );
}
