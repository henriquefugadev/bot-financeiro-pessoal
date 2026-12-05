"use client";

import Link from "next/link";
import MonthPicker from "@/components/MonthPicker";
import { Card, Empty, ErrorBox, Row, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { brl, shortDate } from "@/lib/format";
import { isMonthKey, monthKey } from "@/lib/month";
import type { ReceiptSummary } from "@/lib/types";

export default function ReceiptsView({ m }: { m?: string }) {
  const month = isMonthKey(m) ? m : monthKey();
  const { data, error, mutate } = useApi<{ total: string; receipts: ReceiptSummary[] }>(`/api/receipts?month=${month}`);
  const send = (
    <Link href="/notas/enviar" className="rounded-control bg-pen px-4 py-2.5 font-semibold text-white dark:text-paper">
      Enviar nota
    </Link>
  );

  return (
    <>
      <div className="mb-5 flex items-center justify-between gap-3">
        <MonthPicker month={month} basePath="/notas" />
        <span className="hidden md:block">{send}</span>
      </div>
      {error && <ErrorBox error={error} retry={() => mutate()} />}
      {!data && !error && <Skeleton />}
      {data && (
        <div className="max-w-2xl">
          <p className="mb-3 px-1 text-muted">
            {data.receipts.length} {data.receipts.length === 1 ? "nota" : "notas"} no mês, somando{" "}
            <span className="font-semibold text-ink">{brl(data.total)}</span>
          </p>
          <Card>
            {data.receipts.length === 0 && (
              <Empty action={send}>Nenhuma nota neste mês. Mande a foto pelo Telegram ou envie por aqui.</Empty>
            )}
            {data.receipts.map((r) => (
              <Row key={r.id} href={`/notas/${r.id}`} left={r.store ?? "Nota fiscal"}
                sub={`${shortDate(r.purchased_at)}, ${r.items_count} itens, ${r.category}`} right={brl(r.total_amount)} />
            ))}
          </Card>
          <div className="mt-4 md:hidden">{data.receipts.length > 0 && send}</div>
        </div>
      )}
    </>
  );
}
