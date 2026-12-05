// Mês como "AAAA-MM" (o mesmo formato que o backend aceita em ?month=).

const NAMES = [
  "janeiro", "fevereiro", "março", "abril", "maio", "junho",
  "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
];

export function monthKey(d: Date = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function shiftMonth(key: string, delta: number): string {
  const [y, m] = key.split("-").map(Number);
  const idx = y * 12 + (m - 1) + delta;
  return `${Math.floor(idx / 12)}-${String((idx % 12) + 1).padStart(2, "0")}`;
}

export function isMonthKey(v: string | null | undefined): v is string {
  return !!v && /^\d{4}-(0[1-9]|1[0-2])$/.test(v);
}

export function monthName(key: string): string {
  return NAMES[Number(key.slice(5, 7)) - 1];
}

export function monthLabel(key: string): string {
  const name = monthName(key);
  return `${name[0].toUpperCase()}${name.slice(1)} de ${key.slice(0, 4)}`;
}

/** "2026-10-01" ou "2026-10" -> "out" */
export function monthShort(key: string): string {
  return monthName(key).slice(0, 3);
}
