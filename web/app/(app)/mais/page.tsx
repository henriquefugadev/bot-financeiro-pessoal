"use client";

import { useEffect, useState } from "react";
import { Button, Card, SectionTitle } from "@/components/ui";
import { useApi } from "@/lib/api";
import { supabase } from "@/lib/supabase";

type Theme = "sistema" | "claro" | "escuro";

function applyTheme(t: Theme) {
  localStorage.setItem("tema", t);
  const dark = t === "escuro" || (t === "sistema" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

export default function MorePage() {
  const { data: me } = useApi<{ email: string }>("/api/me");
  const [theme, setTheme] = useState<Theme>("sistema");
  useEffect(() => setTheme((localStorage.getItem("tema") as Theme) || "sistema"), []);

  return (
    <div className="max-w-2xl">
      <h1 className="mb-5 text-xl font-semibold">Mais</h1>

      <SectionTitle>Aparência</SectionTitle>
      <Card className="p-1">
        <div className="grid grid-cols-3 gap-1" role="radiogroup" aria-label="Tema">
          {(["sistema", "claro", "escuro"] as Theme[]).map((t) => (
            <button key={t} role="radio" aria-checked={theme === t} onClick={() => { setTheme(t); applyTheme(t); }}
              className={`rounded-control py-2 capitalize ${theme === t ? "bg-pen-soft font-semibold" : "text-muted"}`}>
              {t === "sistema" ? "Automático" : t}
            </button>
          ))}
        </div>
      </Card>

      <SectionTitle>Conta</SectionTitle>
      <Card className="flex items-center justify-between gap-3 p-4">
        <span className="truncate text-muted">{me?.email ?? "…"}</span>
        <Button variant="ghost" onClick={async () => { await supabase().auth.signOut(); window.location.href = "/login"; }}>
          Sair
        </Button>
      </Card>

    </div>
  );
}
