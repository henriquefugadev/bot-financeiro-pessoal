"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import Sheet from "@/components/Sheet";
import { Button, Card, ErrorBox, PageHeader, Row, SectionTitle, Skeleton } from "@/components/ui";
import { api, refresh, useApi } from "@/lib/api";
import { brl, longDate, qty } from "@/lib/format";
import { RECEIPT_CATEGORIES, type ReceiptDetail } from "@/lib/types";

const MODE: Record<string, string> = {
  auto: "Soma dos itens bateu com o total",
  user_total: "Salva com o total da nota (a soma não bateu)",
  user_sum: "Salva com a soma dos itens (a soma não bateu)",
};

export default function ReceiptDetailView({ id }: { id: string }) {
  const router = useRouter();
  const { data, error, mutate } = useApi<ReceiptDetail>(`/api/receipts/${id}`);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [photo, setPhoto] = useState(false);

  async function setCategory(category: string) {
    if (!data || category === data.category) return;
    await api(`/api/receipts/${id}`, { method: "PATCH", json: { category } });
    await Promise.all([mutate(), refresh("/api/consumo", "/api/fuel", "/api/receipts")]);
  }

  async function remove() {
    setBusy(true);
    try {
      await api(`/api/receipts/${id}`, { method: "DELETE" });
      await refresh("/api/consumo", "/api/fuel", "/api/receipts", "/api/products");
      router.push("/notas");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Não foi possível excluir.");
      setBusy(false);
    }
  }

  const month = data?.purchased_at.slice(0, 7);

  return (
    <>
      <PageHeader title={data?.store ?? "Nota fiscal"} back={month ? `/notas?m=${month}` : "/notas"} />
      {error && <ErrorBox error={error} retry={() => mutate()} />}
      {!data && !error && <Skeleton lines={8} />}
      {data && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div>
            <Card className="p-5">
              <p className="text-3xl font-semibold">{brl(data.total_amount)}</p>
              <p className="mt-1 text-muted">
                {longDate(data.purchased_at)}, {data.items.length} itens
                {data.payment_method ? `, ${data.payment_method.toLowerCase()}` : ""}
              </p>
              <p className="mt-3 text-sm text-muted">{MODE[data.confirmation_mode] ?? ""}</p>
              {Number(data.discount_amount) > 0 && (
                <p className="text-sm text-muted">Descontos: {brl(data.discount_amount)}</p>
              )}
            </Card>

            <SectionTitle>Itens</SectionTitle>
            <Card>
              {data.items.map((i) => (
                <Row key={i.id} href={`/produto?key=${encodeURIComponent(i.key)}&m=${month}`} left={i.name}
                  sub={`${qty(i.quantity)} ${(i.unit || "un").toLowerCase()}${i.unit_price ? ` × ${brl(i.unit_price)}` : ""}`}
                  right={brl(i.total_price)}
                  rightSub={Number(i.discount) > 0 ? `−${brl(i.discount)}` : undefined} />
              ))}
            </Card>
          </div>

          <div className="space-y-4">
            <Card className="p-4">
              <label className="block">
                <span className="text-sm text-muted">Categoria no fluxo de caixa</span>
                <select value={data.category} onChange={(e) => setCategory(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line bg-surface px-3 py-2.5">
                  {Array.from(new Set([data.category, ...RECEIPT_CATEGORIES])).map((c) => <option key={c}>{c}</option>)}
                </select>
              </label>
            </Card>

            {data.image_url && (
              <Card className="overflow-hidden">
                {data.is_pdf ? (
                  <a href={data.image_url} target="_blank" rel="noreferrer" className="block p-4 text-pen underline">Abrir o PDF da nota</a>
                ) : (
                  <button type="button" onClick={() => setPhoto(true)} className="block w-full" aria-label="Ver foto da nota">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={data.image_url} alt="Foto da nota fiscal" className="max-h-80 w-full object-cover object-top" />
                  </button>
                )}
              </Card>
            )}

            {data.store_cnpj && <p className="px-1 text-sm text-muted">CNPJ {data.store_cnpj}{data.store_address ? `, ${data.store_address}` : ""}</p>}

            <Card className="p-4">
              {!confirm ? (
                <Button variant="danger" className="w-full" onClick={() => setConfirm(true)}>Excluir nota</Button>
              ) : (
                <div>
                  <p className="mb-3">Excluir esta nota de {brl(data.total_amount)}, com os {data.items.length} itens{data.image_url ? " e a foto" : ""}? Não dá pra desfazer.</p>
                  <div className="flex gap-2">
                    <Button variant="ghost" onClick={() => setConfirm(false)} disabled={busy}>Cancelar</Button>
                    <Button variant="danger" className="flex-1" onClick={remove} disabled={busy}>
                      {busy ? "Excluindo…" : "Excluir de vez"}
                    </Button>
                  </div>
                </div>
              )}
              {msg && <p role="alert" className="mt-2 text-sm text-alert">{msg}</p>}
            </Card>
          </div>
        </div>
      )}

      <Sheet open={photo} onClose={() => setPhoto(false)} title="Foto da nota">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {data?.image_url && <img src={data.image_url} alt="Foto da nota fiscal" className="w-full rounded-control" />}
      </Sheet>
    </>
  );
}
