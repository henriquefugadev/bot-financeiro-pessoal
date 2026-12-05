"use client";

import Link from "next/link";
import { monthKey, monthLabel, shiftMonth } from "@/lib/month";

/** ‹ Outubro de 2026 › — troca o ?m= da página atual. */
export default function MonthPicker({ month, basePath, extra = "" }: { month: string; basePath: string; extra?: string }) {
  const current = monthKey();
  const href = (m: string) => `${basePath}?m=${m}${extra}`;
  const next = shiftMonth(month, 1);
  const arrow = "rounded-control p-2 text-muted hover:bg-surface hover:text-ink";
  return (
    <div className="flex items-center gap-1">
      <Link href={href(shiftMonth(month, -1))} aria-label="Mês anterior" className={arrow}>
        <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden>
          <path d="M12.5 4.5 7 10l5.5 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </Link>
      <span className="min-w-36 text-center font-semibold">{monthLabel(month)}</span>
      {next <= current ? (
        <Link href={href(next)} aria-label="Próximo mês" className={arrow}>
          <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden>
            <path d="M7.5 4.5 13 10l-5.5 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </Link>
      ) : (
        <span className="w-[34px]" />
      )}
    </div>
  );
}
