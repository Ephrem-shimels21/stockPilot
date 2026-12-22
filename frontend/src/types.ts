// The shapes of the data the backend sends. They mirror the dicts in backend/app/main.py.

export type OrderStatus = "draft" | "approved" | "rejected";

export type OrderLine = {
  ingredient: string;
  quantity: number;
  unit: string;
  unit_price: number;
  reason: string;
  missing: number; // how much the supplier said it cannot deliver
};

export type Order = {
  id: number;
  supplier: string;
  needed_for: string;
  status: OrderStatus;
  decided_by: string | null;
  emailed: boolean;
  in_calendar: boolean;
  total: number;
  expected_total: number; // total minus what the supplier cannot deliver
  invoice: Invoice | null; // the latest checked invoice
  lines: OrderLine[];
};

export type Quote = {
  supplier: string;
  status: "requested" | "price_asked" | "offered" | "declined" | "no_price";
  unit_price: number | null;
};

export type Incident = {
  id: number;
  status: "collecting_quotes" | "recommended" | "no_offer" | "no_alternative";
  ingredient: string;
  missing_quantity: number;
  unit: string;
  supplier: string;
  needed_for: string;
  impact: string;
  revenue_at_risk: number;
  quotes: Quote[];
  replacement_order: Order | null;
};

export type Supplier = { id: number; name: string; email: string };

export type Email = {
  id: number;
  supplier: string;
  direction: "in" | "out";
  subject: string;
  body: string;
  status: string;
  created_at: string;
};

export type InboundResult = { message_status: string; note: string; incidents: Incident[] };

export type Forecast = {
  day: string;
  max_temp_c: number;
  weather_source: string;
  is_holiday: boolean;
  dishes: { name: string; expected_sales: number; reason: string }[];
  ingredients: { name: string; unit: string; needed: number; in_stock: number; enough: boolean }[];
};

export type Accuracy = { days_tested: number; forecast_error: number; simple_guess_error: number };

export type JobRun = { name: string; started_at: string; finished_at: string | null; ok: boolean; summary: string };

export type AgentStatus = {
  google_connected: boolean;
  gemini_configured: boolean;
  scheduler_on: boolean;
  jobs: Record<"plan" | "sync", JobRun | null>;
};

export type InvoiceFinding = { item: string; problem: string; extra_cost: number };

export type Invoice = {
  id: number;
  order_id: number;
  billed_total: number;
  expected_total: number;
  overcharge: number;
  findings: InvoiceFinding[];
  claim_sent: boolean;
};

export type InvoiceUpload = { text: string; file_base64?: string; mime_type?: string };
