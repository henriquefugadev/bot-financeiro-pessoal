"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { Button, Card, Empty, ErrorBox, Row, SectionTitle, Skeleton } from "@/components/ui";
import { api, refresh, useApi } from "@/lib/api";
import { brl, longDate, qty } from "@/lib/format";
import type { Fillup, FuelSummary } from "@/lib/types";

const FuelChart = dynamic(() => import("@/components/FuelChart"), { ssr: false });

const liter = (v: string) => `R$ ${Number(v).toFixed(3).replace(".", ",")}`;

export default function FuelView() {
  const { data, error, mutate } = useApi<FuelSummary>("/api/fuel?months=12");
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    try {
      const f = await api<Fillup>("/api/fuel", { method: "POST", json: { text: `abasteci ${text.replace(/^abasteci\s*/i, "")}` } });
      setMsg({ ok: true, text: `Salvo: ${qty(f.liters)} L a ${liter(f.price_per_liter)} = ${brl(f.total)}` });
      setText("");
      await Promise.all([mutate(), refresh("/api/consumo")]);
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : "Não foi possível salvar." });
    } finally {
      setBusy(false);
    }
  }

  async function remove(f: Fillup) {
    await api(`/api/fuel/${f.id}`, { method: "DELETE" });
    await Promise.all([mutate(), refresh("/api/consumo")]);
  }

  return (
    <>
      <h1 className="mb-5 text-xl font-semibold">Combustível</h1>
      <form onSubmit={add} className="mb-6 flex gap-2">
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Abastecimento"
          placeholder="40L a 6,19 no Shell Centro"
          className="min-w-0 flex-1 rounded-control border border-line bg-surface px-3 py-2.5 outline-none focus:border-pen" />
        <Button type="submit" disabled={busy}>Lançar</Button>
      </form>
      {msg && <p role="status" className={`-mt-4 mb-6 px-1 text-sm ${msg.ok ? "text-gain" : "text-alert"}`}>{msg.text}</p>}

      {error && <ErrorBox error={error} retry={() => mutate()} />}
      {!data && !error && <Skeleton lines={5} />}
      {data && data.fillups.length === 0 && (
        <Card><Empty>Nenhum abastecimento ainda. Lance acima, mande <i>abasteci 40L a 6,19</i> no bot ou a foto do cupom.</Empty></Card>
      )}
      {data && data.fillups.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div>
            <Card className="p-5">
              <div className="mb-3 flex items-baseline justify-between gap-3">
                <h2 className="font-semibold">Preço do litro</h2>
                {data.avg_price && <span className="text-sm text-muted">média {liter(data.avg_price)}</span>}
              </div>
              <FuelChart data={data.price_series} />
              <p className="mt-3 text-sm text-muted">{qty(data.liters)} L, {brl(data.total)} nos últimos 12 meses</p>
            </Card>
            <SectionTitle>Postos (mais barato primeiro)</SectionTitle>
            <Card>
              {data.stations.map((s, i) => (
                <Row key={s.station} left={<>{i === 0 && data.stations.length > 1 ? "🏆 " : ""}{s.station}</>}
                  sub={`${s.count} ${s.count === 1 ? "abastecimento" : "abastecimentos"}, mínimo ${liter(s.min_price)}`}
                  right={liter(s.avg_price)} rightSub="média" />
              ))}
            </Card>
          </div>
          <div>
            <SectionTitle>Abastecimentos</SectionTitle>
            <Card>
              {[...data.fillups].reverse().map((f) => (
                <Row key={f.id} href={f.receipt_id ? `/notas/${f.receipt_id}` : undefined}
                  left={f.station} sub={`${longDate(f.date)}, ${qty(f.liters)} L${f.source === "foto" ? ", com nota" : ""}`}
                  right={liter(f.price_per_liter)}
                  rightSub={f.source === "texto"
                    ? <button className="text-pen underline" onClick={(e) => { e.preventDefault(); remove(f); }}>excluir</button>
                    : brl(f.total)} />
              ))}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
