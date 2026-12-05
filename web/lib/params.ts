import { isMonthKey, monthKey } from "./month";

export type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export function one(v: string | string[] | undefined): string | undefined {
  return Array.isArray(v) ? v[0] : v;
}

export function monthFrom(v: string | string[] | undefined): string {
  const m = one(v);
  return isMonthKey(m) ? m : monthKey();
}
