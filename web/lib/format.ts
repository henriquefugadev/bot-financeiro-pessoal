// O backend manda dinheiro como string decimal ("1234.50"). Aqui só formatamos pra exibir.

type Num = string | number | null | undefined;

const brlFmt = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const brlInt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });

export function num(v: Num): number {
  if (v === null || v === undefined || v === "") return 0;
  return typeof v === "number" ? v : Number(v);
}

export function brl(v: Num, opts: { cents?: boolean } = {}): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = num(v);
  const body = (opts.cents === false ? brlInt : brlFmt).format(Math.abs(n));
  return `${n < 0 ? "−" : ""}R$ ${body}`;
}

export function pct(v: Num, digits = 0): string {
  if (v === null || v === undefined || v === "") return "—";
  return `${(num(v) * 100).toFixed(digits).replace(".", ",")}%`;
}

export function qty(v: Num): string {
  const n = num(v);
  return Number.isInteger(n) ? String(n) : String(n).replace(".", ",");
}

/** "2026-10-05" ou ISO com hora -> "05/10" (a data já vem no fuso do app). */
export function shortDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return y ? `${d}/${m}` : iso;
}

export function longDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${y}`;
}

/** Texto digitado pelo usuário ("1.234,56", "120,5", "80") -> "1234.56"; null se inválido ou ≤ 0. */
export function parseMoney(text: string): string | null {
  let t = text.trim().replace(/^R\$\s*/i, "").replace(/\s/g, "");
  if (/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(t)) t = t.replace(/\./g, "").replace(",", ".");
  else if (/^\d+(,\d{1,2})?$/.test(t)) t = t.replace(",", ".");
  else if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const n = Number(t);
  return n > 0 ? n.toFixed(2) : null;
}

export function today(): string {
  const d = new Date();
  const p = (x: number) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
