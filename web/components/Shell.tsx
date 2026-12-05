"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const NAV = [
  { href: "/", label: "Consumo", match: (p: string) => p === "/" || p.startsWith("/produto"),
    icon: "M4 6h12M4 10h8M4 14h10" },
  { href: "/combustivel", label: "Combustível", match: (p: string) => p.startsWith("/combustivel"),
    icon: "M5 17V4h7v13M5 9h7M12 7l3 2v6a1 1 0 0 0 2 0V8l-2-2" },
  { href: "/notas", label: "Notas", match: (p: string) => p.startsWith("/notas"),
    icon: "M6 3h8v14l-2-1.3-2 1.3-2-1.3L6 17zM8.5 7h3M8.5 10h3" },
  { href: "/carteira", label: "Carteira", match: (p: string) => p.startsWith("/carteira"),
    icon: "M4 16V9M8 16V5M12 16v-4M16 16V7" },
  { href: "/mais", label: "Mais", match: (p: string) => p.startsWith("/mais"),
    icon: "M5 10h.01M10 10h.01M15 10h.01" },
];

function Icon({ d }: { d: string }) {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden>
      <path d={d} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname() || "/";
  return (
    <div className="md:flex">
      {/* desktop: lateral */}
      <aside className="sticky top-0 hidden h-dvh w-56 shrink-0 flex-col border-r border-line px-4 py-6 md:flex">
        <Link href="/" className="mb-8 flex items-center gap-2 px-2 font-semibold">
          <span className="flex gap-0.5" aria-hidden>
            <span className="h-1.5 w-6 rounded-full bg-pen" />
            <span className="h-1.5 w-3 rounded-full bg-gain" />
          </span>
          Nosso consumo
        </Link>
        <nav className="space-y-1">
          {NAV.map((n) => {
            const active = n.match(path);
            return (
              <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
                className={`flex items-center gap-3 rounded-control px-3 py-2 ${active ? "bg-pen-soft font-semibold text-ink" : "text-muted hover:text-ink"}`}>
                <Icon d={n.icon} />
                {n.label}
              </Link>
            );
          })}
        </nav>
      </aside>

      <main className="mx-auto w-full max-w-5xl px-4 pb-28 pt-5 md:px-8 md:pb-12 md:pt-8">{children}</main>

      {/* celular: barra inferior */}
      <nav className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-5 border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] md:hidden">
        {NAV.map((n) => {
          const active = n.match(path);
          return (
            <Link key={n.href} href={n.href} aria-current={active ? "page" : undefined}
              className={`flex flex-col items-center gap-1 py-2.5 text-xs ${active ? "font-semibold text-pen" : "text-muted"}`}>
              <Icon d={n.icon} />
              {n.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
