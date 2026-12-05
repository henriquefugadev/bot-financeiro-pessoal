// Formato das respostas de /api (backend/app/web_api.py). Dinheiro = string decimal.
export type Money = string;
// Consumo (/api/consumo): semana (seg-dom) ou mês
export type Period = "semana" | "mes";
export interface ConsumoTotals { mercado: Money; combustivel: Money; total: Money }
export interface Consumo extends ConsumoTotals {
  period: Period; start: string; end: string;
  previous: ConsumoTotals & { start: string };
  receipts_count: number; fuel_liters: string; fuel_fillups: number;
  by_item_category: { category: string; total: Money }[];
  top_items: { key: string; name: string; total: Money; quantity: string; unit: string | null; count: number }[];
}

// Combustível (/api/fuel)
export interface Fillup {
  id: string; date: string; liters: string; price_per_liter: string; total: Money; station: string;
  fuel_type: string | null; source: "foto" | "texto"; receipt_id: string | null;
}
export interface Station { station: string; count: number; avg_price: string; min_price: string; last_date: string }
export interface FuelSummary {
  fillups: Fillup[]; price_series: { date: string; price_per_liter: string; station: string }[];
  stations: Station[]; cheapest_station: Station | null; liters: string; total: Money; avg_price: string | null;
}

export interface ReceiptSummary {
  id: string; store: string | null; purchased_at: string; total_amount: Money; category: string; items_count: number;
}

export interface ReceiptItem {
  id: string; line_number: number | null; name: string; key: string; code: string | null; quantity: string;
  unit: string | null; unit_price: Money | null; total_price: Money; discount: Money;
}

export interface ReceiptDetail extends ReceiptSummary {
  store_cnpj: string | null; store_address: string | null; items_sum: Money | null; discount_amount: Money;
  payment_method: string | null; confirmation_mode: string; image_url: string | null; is_pdf: boolean;
  items: ReceiptItem[];
}

export interface StoreRow { store_id: string; store: string; total: Money; count: number }
export interface ProductRow { key: string; name: string; total: Money; quantity: string; unit: string | null; count: number }

export interface Purchase {
  receipt_id: string; purchased_at: string; store: string | null; quantity: string; unit: string | null;
  unit_price: Money | null; total: Money;
}

export interface ProductHistory {
  key: string; name: string;
  this_month: { total: Money; quantity: string };
  last_month: { total: Money; quantity: string };
  purchases: Purchase[]; cheapest: Purchase | null;
  duration: Duration;
  by_store: { store: string; min: Money; avg: Money; count: number }[];
}

export interface Duration {
  status: "ok" | "poucos_dados"; purchases: number; first: string | null; last: string | null; unit: string | null;
  message?: string; days_per_unit?: string; days_between_purchases?: string; next_purchase?: string; overdue?: boolean;
}

export interface PendingItem { name: string; quantity: string; unit: string | null; unit_price: Money | null; total_price: Money; discount: Money }

export interface UploadOutcome {
  status: "saved" | "pending" | "duplicate" | "no_items" | "error" | "discarded" | "resolved" | "no_total";
  error: string | null;
  receipt?: ReceiptSummary;
  warnings?: string[];
  line_issues?: string[];
  pending?: {
    id: string; store: string; purchased_at: string | null; reason: string | null; total_amount: Money | null;
    items_sum: Money; difference: Money | null; line_issues: string[]; items: PendingItem[];
  };
}

export interface ClassRow { code: string; name: string; value: Money; share: string; target: string }
export interface GoalPortfolio {
  code: string; name: string; kind: string; priority: number; value: Money; target_amount: Money | null;
  progress: string | null; classes: ClassRow[];
  assets: { code: string; class_code: string; class_name: string; value: Money }[];
}
export interface Portfolio {
  error?: string; total: Money; goals: GoalPortfolio[]; outside: { code: string; value: Money | null }[];
  prices_from: string | null; prices_to: string | null;
}

export interface GoalProgress {
  code: string; name: string; kind: "reserva" | "mensal" | "datada" | "longo_prazo"; value: Money;
  target_amount: Money | null; progress: string | null; missing?: Money; monthly_amount?: Money | null; done?: boolean;
  target_date?: string; months_left?: number; needed_monthly?: Money; income_now?: Money; income_goal?: Money;
}
export interface Goals { error?: string; goals: GoalProgress[]; monthly_total: Money }

export const RECEIPT_CATEGORIES = ["Mercado", "Combustível"] as const;
