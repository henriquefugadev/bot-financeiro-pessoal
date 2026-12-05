"use client";

import useSWR, { mutate as globalMutate, type SWRConfiguration } from "swr";
import { supabase } from "./supabase";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function token(): Promise<string> {
  if (!process.env.NEXT_PUBLIC_SUPABASE_URL) return ""; // dev sem Supabase (dev_web.py)
  const { data } = await supabase().auth.getSession();
  return data.session?.access_token ?? "";
}

export async function api<T = unknown>(
  path: string,
  init: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(path, {
    ...rest,
    headers: {
      Authorization: `Bearer ${await token()}`,
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  const body = await res.json().catch(() => ({}));
  if (res.status === 401 && typeof window !== "undefined") {
    await supabase().auth.signOut();
    window.location.href = "/login";
  }
  if (!res.ok && !(res.status === 409 && body?.error)) {
    const detail = typeof body?.detail === "string" ? body.detail : `Erro ${res.status}`;
    throw new ApiError(res.status, detail);
  }
  return body as T;
}

export function useApi<T>(path: string | null, config?: SWRConfiguration<T>) {
  return useSWR<T>(path, (p: string) => api<T>(p), { revalidateOnFocus: true, ...config });
}

/** Revalida tudo que começa com algum dos prefixos (ex.: depois de lançar um gasto). */
export function refresh(...prefixes: string[]) {
  return globalMutate((key) => typeof key === "string" && prefixes.some((p) => key.startsWith(p)));
}
