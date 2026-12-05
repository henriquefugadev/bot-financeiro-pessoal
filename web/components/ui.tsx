"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { brl, num } from "@/lib/format";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-card border border-line bg-surface ${className}`}>{children}</section>;
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-2 mt-8 flex items-baseline justify-between px-1 first:mt-0">
      <h2 className="font-semibold">{children}</h2>
      {action}
    </div>
  );
}

export function Button({
  children, onClick, variant = "primary", type = "button", disabled, className = "",
}: {
  children: ReactNode; onClick?: () => void; variant?: "primary" | "ghost" | "danger"; type?: "button" | "submit";
  disabled?: boolean; className?: string;
}) {
  const styles = {
    primary: "bg-pen text-white dark:text-paper",
    ghost: "border border-line bg-surface text-ink",
    danger: "border border-alert/40 bg-surface text-alert",
  }[variant];
  return (
    <button
      type={type} onClick={onClick} disabled={disabled}
      className={`rounded-control px-4 py-2.5 font-semibold disabled:opacity-50 ${styles} ${className}`}
    >
      {children}
    </button>
  );
}

/** Linha de caderninho: nome à esquerda, valor à direita. */
export function Row({
  href, onClick, left, sub, right, rightSub, bar,
}: {
  href?: string; onClick?: () => void; left: ReactNode; sub?: ReactNode; right: ReactNode; rightSub?: ReactNode;
  bar?: { value: number; tone: "pen" | "gain" };
}) {
  const body = (
    <div className="px-4 py-3">
      <div className="flex items-baseline justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate">{left}</div>
          {sub && <div className="truncate text-sm text-muted">{sub}</div>}
        </div>
        <div className="shrink-0 text-right">
          <div className="font-semibold">{right}</div>
          {rightSub && <div className="text-sm text-muted">{rightSub}</div>}
        </div>
      </div>
      {bar && (
        <div className="mt-2 h-1 overflow-hidden rounded-full bg-line" aria-hidden>
          <div
            className={`h-full rounded-full ${bar.tone === "gain" ? "bg-gain" : "bg-pen"}`}
            style={{ width: `${Math.max(2, Math.min(100, bar.value * 100))}%` }}
          />
        </div>
      )}
    </div>
  );
  const cls = "block w-full text-left border-b border-line last:border-b-0 hover:bg-paper/60";
  if (href) return <Link href={href} className={cls}>{body}</Link>;
  if (onClick) return <button type="button" onClick={onClick} className={cls}>{body}</button>;
  return <div className={cls}>{body}</div>;
}

export function Delta({ now, before, kind = "saida" }: { now: string; before: string; kind?: "saida" | "entrada" }) {
  const diff = num(now) - num(before);
  if (!num(before) && !num(now)) return null;
  if (!num(before)) return <span className="text-sm text-muted">sem lançamentos no mês anterior</span>;
  const pctv = Math.round((diff / num(before)) * 100);
  const word = diff === 0 ? "igual ao" : diff > 0 ? "a mais que o" : "a menos que o";
  const value = diff === 0 ? "" : `${brl(Math.abs(diff))} (${Math.abs(pctv)}%) `;
  const good = kind === "entrada" ? diff > 0 : diff < 0;
  return (
    <span className={`text-sm ${good && diff !== 0 ? "text-gain" : "text-muted"}`}>
      {value}
      {word} mês anterior
    </span>
  );
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="px-4 py-8 text-center text-muted">
      <p>{children}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Não foi possível carregar.";
  return (
    <Card className="p-4">
      <p className="text-alert">{msg}</p>
      {retry && <button className="mt-2 text-sm text-pen underline" onClick={retry}>Tentar de novo</button>}
    </Card>
  );
}

export function Skeleton({ lines = 4 }: { lines?: number }) {
  return (
    <Card className="p-4" aria-busy>
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="my-3 h-4 animate-pulse rounded bg-line" style={{ width: `${90 - i * 12}%` }} />
      ))}
    </Card>
  );
}

export function PageHeader({ title, back, action }: { title: ReactNode; back?: string; action?: ReactNode }) {
  return (
    <header className="mb-5 flex items-center gap-3">
      {back && (
        <Link href={back} aria-label="Voltar" className="-ml-2 rounded-control p-2 text-muted hover:text-ink">
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden>
            <path d="M12.5 4.5 7 10l5.5 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </Link>
      )}
      <h1 className="min-w-0 flex-1 truncate text-xl font-semibold">{title}</h1>
      {action}
    </header>
  );
}
