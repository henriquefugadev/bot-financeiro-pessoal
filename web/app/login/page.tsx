"use client";

import { useState } from "react";
import { loginErrorMessage } from "@/lib/authError";
import { supabase } from "@/lib/supabase";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);
  const spaces = password !== password.trim();
  const configMissing =
    typeof window !== "undefined" && new URLSearchParams(window.location.search).get("erro") === "config";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const { error } = await supabase().auth.signInWithPassword({ email: email.trim(), password });
    if (error) {
      setError(loginErrorMessage(error));
      setBusy(false);
      return;
    }
    window.location.href = "/";
  }

  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-6">
      <div className="mb-10">
        <div className="mb-6 flex gap-1" aria-hidden>
          <span className="h-2 w-16 rounded-full bg-pen" />
          <span className="h-2 w-8 rounded-full bg-gain" />
        </div>
        <h1 className="text-2xl font-semibold">Nossas contas</h1>
        <p className="mt-2 text-muted">Entre com seu e-mail e senha.</p>
      </div>

      {configMissing && (
        <p className="mb-4 rounded-control bg-pen-soft px-3 py-2 text-sm">
          O site está sem a configuração do Supabase (NEXT_PUBLIC_SUPABASE_URL).
        </p>
      )}

      <form onSubmit={submit} className="space-y-4">
        <label className="block">
          <span className="text-sm text-muted">E-mail</span>
          <input
            type="email" required autoComplete="email" autoCapitalize="none" autoCorrect="off" spellCheck={false}
            inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded-control border border-line bg-surface px-3 py-2.5 outline-none focus:border-pen"
          />
        </label>
        <div>
          <label htmlFor="senha" className="text-sm text-muted">Senha</label>
          <div className="relative mt-1">
            <input
              id="senha" type={show ? "text" : "password"} required autoComplete="current-password"
              autoCapitalize="none" autoCorrect="off" spellCheck={false} value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-control border border-line bg-surface py-2.5 pl-3 pr-12 outline-none focus:border-pen"
            />
            <button
              type="button" onClick={() => setShow((v) => !v)} aria-pressed={show}
              aria-label={show ? "Esconder senha" : "Mostrar senha"}
              className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-control text-muted hover:text-ink"
            >
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden>
                <path d="M1.8 10S4.8 4.5 10 4.5 18.2 10 18.2 10 15.2 15.5 10 15.5 1.8 10 1.8 10Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
                <circle cx="10" cy="10" r="2.6" stroke="currentColor" strokeWidth="1.6" />
                {show && <path d="M3 3l14 14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />}
              </svg>
            </button>
          </div>
          {spaces && <p className="mt-1 text-sm text-muted">A senha começa ou termina com espaço. Confira se é isso mesmo.</p>}
        </div>
        {error && <p role="alert" className="text-sm text-alert">{error}</p>}
        <button
          type="submit" disabled={busy}
          className="w-full rounded-control bg-pen py-2.5 font-semibold text-white disabled:opacity-60 dark:text-paper"
        >
          {busy ? "Entrando…" : "Entrar"}
        </button>
      </form>
    </main>
  );
}
