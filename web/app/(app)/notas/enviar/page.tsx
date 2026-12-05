"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Button, Card, PageHeader, Row, SectionTitle } from "@/components/ui";
import { api, refresh } from "@/lib/api";
import { brl, longDate, qty } from "@/lib/format";
import { prepareUpload } from "@/lib/image";
import type { UploadOutcome } from "@/lib/types";

type Phase = "idle" | "reading" | "done";

export default function SendReceiptPage() {
  const input = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [out, setOut] = useState<UploadOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(file: File) {
    setPhase("reading");
    setError(null);
    setOut(null);
    try {
      const { blob, type } = await prepareUpload(file);
      const res = await api<UploadOutcome>("/api/receipts/upload", {
        method: "POST", body: blob, headers: { "Content-Type": type },
      });
      setOut(res);
      if (res.status === "saved") await refresh("/api/consumo", "/api/fuel", "/api/receipts");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Não foi possível enviar.");
    } finally {
      setPhase("done");
      if (input.current) input.current.value = "";
    }
  }

  async function resolve(action: "total" | "sum" | "discard") {
    if (!out?.pending) return;
    setBusy(true);
    try {
      const res = await api<UploadOutcome>(`/api/receipts/pending/${out.pending.id}`, { method: "POST", json: { action } });
      setOut(res);
      await refresh("/api/consumo", "/api/fuel", "/api/receipts");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="Enviar nota" back="/notas" />

      <input ref={input} type="file" accept="image/*,application/pdf" className="hidden"
        onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />

      {phase !== "reading" && !out?.pending && (
        <Card className="p-5">
          <p>Tire uma foto da nota inteira, do nome do mercado até o TOTAL, reta e com boa luz. PDF também serve.</p>
          <Button className="mt-4 w-full" onClick={() => input.current?.click()}>
            {out ? "Enviar outra nota" : "Escolher foto ou PDF"}
          </Button>
        </Card>
      )}

      {phase === "reading" && (
        <Card className="p-5" aria-live="polite">
          <p className="font-semibold">Lendo a nota…</p>
          <p className="mt-1 text-sm text-muted">Leva uns 10 segundos.</p>
          <div className="mt-4 h-1 overflow-hidden rounded-full bg-line">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-pen" />
          </div>
        </Card>
      )}

      {error && <p role="alert" className="mt-4 text-alert">{error}</p>}

      {out && <Result out={out} busy={busy} onResolve={resolve} />}
    </div>
  );
}

function Result({ out, busy, onResolve }: { out: UploadOutcome; busy: boolean; onResolve: (a: "total" | "sum" | "discard") => void }) {
  if (out.status === "saved" && out.receipt) {
    return (
      <Card className="mt-4 p-5" aria-live="polite">
        <p className="font-semibold text-gain">Nota salva</p>
        <p className="mt-1">{out.receipt.store}, {longDate(out.receipt.purchased_at)}: {brl(out.receipt.total_amount)}, {out.receipt.items_count} itens.</p>
        {!!out.line_issues?.length && <p className="mt-2 text-sm text-muted">Confira: {out.line_issues.slice(0, 3).join("; ")}</p>}
        {!!out.warnings?.length && <p className="mt-1 text-sm text-muted">{out.warnings.join("; ")}</p>}
        <Link href={`/notas/${out.receipt.id}`} className="mt-3 inline-block text-pen underline">Ver a nota</Link>
      </Card>
    );
  }
  if (out.status === "duplicate") {
    return (
      <Card className="mt-4 p-5">
        <p className="font-semibold">Essa nota já estava salva</p>
        {out.receipt && <Link href={`/notas/${out.receipt.id}`} className="mt-2 inline-block text-pen underline">Ver a nota salva</Link>}
      </Card>
    );
  }
  if (out.status === "discarded") return <Card className="mt-4 p-5">Nota descartada. Nada foi salvo.</Card>;
  if (out.status === "resolved") return <Card className="mt-4 p-5">Essa nota já tinha sido resolvida.</Card>;
  if (out.status === "no_items") {
    return <Card className="mt-4 p-5">Não encontrei itens nessa imagem. Confira se a foto mostra a nota inteira e está nítida.</Card>;
  }
  if (out.status === "error" || out.status === "no_total") {
    return <Card className="mt-4 p-5 text-alert">{out.error ?? "Essa nota não tem total lido."}</Card>;
  }

  const p = out.pending!;
  return (
    <div className="mt-2">
      <Card className="p-5">
        <p className="font-semibold">A soma não bateu</p>
        <p className="mt-1 text-muted">{p.store}{p.purchased_at ? `, ${longDate(p.purchased_at)}` : ""}</p>
        <dl className="mt-4 grid grid-cols-3 gap-2 text-sm">
          <div><dt className="text-muted">Total da nota</dt><dd className="font-semibold">{brl(p.total_amount)}</dd></div>
          <div><dt className="text-muted">Soma dos itens</dt><dd className="font-semibold">{brl(p.items_sum)}</dd></div>
          <div><dt className="text-muted">Diferença</dt><dd className="font-semibold">{brl(p.difference)}</dd></div>
        </dl>
        <p className="mt-3 text-sm text-muted">Se faltou item, descarte e mande uma foto mais nítida.</p>
        <div className="mt-4 grid gap-2">
          {p.total_amount && (
            <Button disabled={busy} onClick={() => onResolve("total")}>Salvar com o total da nota ({brl(p.total_amount)})</Button>
          )}
          <Button variant="ghost" disabled={busy} onClick={() => onResolve("sum")}>Salvar com a soma dos itens ({brl(p.items_sum)})</Button>
          <Button variant="danger" disabled={busy} onClick={() => onResolve("discard")}>Descartar</Button>
        </div>
      </Card>
      <SectionTitle>Itens lidos ({p.items.length})</SectionTitle>
      <Card>
        {p.items.map((i, n) => (
          <Row key={n} left={i.name} sub={`${qty(i.quantity)} ${(i.unit || "un").toLowerCase()}`} right={brl(i.total_price)} />
        ))}
      </Card>
    </div>
  );
}
