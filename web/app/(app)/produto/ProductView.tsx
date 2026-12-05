"use client";

import { Card, Empty, ErrorBox, PageHeader, Row, SectionTitle, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { brl, longDate, qty } from "@/lib/format";
import { monthKey, monthName, shiftMonth } from "@/lib/month";
import type { ProductHistory } from "@/lib/types";

export default function ProductView({ productKey }: { productKey: string; m?: string }) {
  const back = "/";
  const { data, error, mutate } = useApi<ProductHistory>(
    productKey ? `/api/products/history?key=${encodeURIComponent(productKey)}` : null,
  );
  const now = monthKey();
  const unit = (data?.purchases[0]?.unit || "un").toLowerCase();

  return (
    <>
      <PageHeader title={data?.name ?? "Produto"} back={back} />
      {error && <ErrorBox error={error} retry={() => mutate()} />}
      {!data && !error && <Skeleton />}
      {data && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div>
            <Card className="grid grid-cols-2 divide-x divide-line">
              {[
                { label: monthName(now), v: data.this_month },
                { label: monthName(shiftMonth(now, -1)), v: data.last_month },
              ].map(({ label, v }) => (
                <div key={label} className="p-4">
                  <p className="text-sm capitalize text-muted">{label}</p>
                  <p className="mt-1 text-2xl font-semibold">{brl(v.total)}</p>
                  <p className="text-sm text-muted">{qty(v.quantity)} {unit}</p>
                </div>
              ))}
            </Card>
            <DurationCard data={data} unit={unit} />
            {data.by_store.length > 1 && (
              <>
                <SectionTitle>Preço por mercado</SectionTitle>
                <Card>
                  {data.by_store.map((s) => (
                    <Row key={s.store} left={s.store} sub={`${s.count} ${s.count === 1 ? "compra" : "compras"}, média ${brl(s.avg)}`}
                      right={`${brl(s.min)}/${unit}`} rightSub="menor" />
                  ))}
                </Card>
              </>
            )}
            {data.cheapest && (
              <p className="mt-3 px-1 text-sm">
                Mais barato nos últimos 12 meses: <span className="font-semibold">{brl(data.cheapest.unit_price)}/{unit}</span>{" "}
                no {data.cheapest.store ?? "mercado"}, em {longDate(data.cheapest.purchased_at)}.
              </p>
            )}
          </div>
          <div>
            <SectionTitle>Compras</SectionTitle>
            <Card>
              {data.purchases.length === 0 && <Empty>Nenhuma compra desse produto nos últimos 12 meses.</Empty>}
              {data.purchases.map((p, i) => (
                <Row key={`${p.receipt_id}-${i}`} href={`/notas/${p.receipt_id}`}
                  left={p.store ?? "Mercado"} sub={`${longDate(p.purchased_at)}, ${qty(p.quantity)} ${(p.unit || "un").toLowerCase()}`}
                  right={`${brl(p.unit_price)}/${(p.unit || "un").toLowerCase()}`} rightSub={brl(p.total)} />
              ))}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

function DurationCard({ data, unit }: { data: ProductHistory; unit: string }) {
  const d = data.duration;
  if (d.status !== "ok") {
    return <p className="mt-3 px-1 text-sm text-muted">Quanto dura: {d.message}</p>;
  }
  const days = Number(d.days_per_unit).toLocaleString("pt-BR", { maximumFractionDigits: 1 });
  return (
    <Card className="mt-4 p-4">
      <p className="text-sm text-muted">Quanto dura</p>
      <p className="mt-1 text-2xl font-semibold">{days} dias por {unit}</p>
      <p className="text-sm text-muted">
        Mediana de {d.purchases} compras. Próxima compra prevista: {d.next_purchase ? longDate(d.next_purchase) : "—"}
        {d.overdue ? " (já passou)" : ""}.
      </p>
    </Card>
  );
}
