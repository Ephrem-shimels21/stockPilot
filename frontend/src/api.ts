// Every call to the backend goes through here, so errors are handled in one place.
import type {
  Accuracy,
  AgentStatus,
  Email,
  Forecast,
  InboundResult,
  Incident,
  Invoice,
  InvoiceUpload,
  JobRun,
  Order,
  Supplier,
} from "./types";

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new ApiError("Cannot reach the backend. Is it running on port 8010?");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(readableError(body) ?? `Request failed (${response.status})`);
  }
  return body as T;
}

// FastAPI sends {"detail": "text"} for our errors and {"detail": [...]} for invalid input.
function readableError(body: unknown): string | null {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d?.msg).filter(Boolean).join(", ");
  return null;
}

const post = { method: "POST" };

export const api = {
  forecast: (temp?: number) => request<Forecast>(temp === undefined ? "/api/forecast" : `/api/forecast?temp=${temp}`),
  accuracy: () => request<Accuracy>("/api/forecast/accuracy"),
  orders: () => request<Order[]>("/api/orders"),
  planOrders: () => request<Order[]>("/api/orders/plan", post),
  decideOrder: (id: number, decision: "approve" | "reject") => request<Order>(`/api/orders/${id}/${decision}`, post),
  incidents: () => request<Incident[]>("/api/incidents"),
  decideIncident: (id: number) => request<Incident>(`/api/incidents/${id}/decide`, post),
  suppliers: () => request<Supplier[]>("/api/suppliers"),
  emails: () => request<Email[]>("/api/emails"),
  status: () => request<AgentStatus>("/api/status"),
  checkInvoice: (orderId: number, upload: InvoiceUpload) =>
    request<Invoice>(`/api/orders/${orderId}/invoice`, { ...post, body: JSON.stringify(upload) }),
  sendClaim: (invoiceId: number) => request<Invoice>(`/api/invoices/${invoiceId}/claim`, post),
  runJob: (name: "plan" | "sync") => request<JobRun>(`/api/jobs/${name}/run`, post),
  sendSupplierEmail: (supplierId: number, body: string) =>
    request<InboundResult>("/api/emails/inbound", {
      ...post,
      body: JSON.stringify({ supplier_id: supplierId, body }),
    }),
};
