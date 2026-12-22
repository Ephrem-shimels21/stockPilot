// Data hooks. Lists refresh every few seconds, so a change made elsewhere
// (Telegram, the scheduler, another tab) appears here on its own.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { InvoiceUpload } from "./types";

const REFRESH_MS = 4000;

export const useOrders = () => useQuery({ queryKey: ["orders"], queryFn: api.orders, refetchInterval: REFRESH_MS });
export const useIncidents = () =>
  useQuery({ queryKey: ["incidents"], queryFn: api.incidents, refetchInterval: REFRESH_MS });
export const useEmails = () => useQuery({ queryKey: ["emails"], queryFn: api.emails, refetchInterval: REFRESH_MS });
export const useSuppliers = () => useQuery({ queryKey: ["suppliers"], queryFn: api.suppliers });
export const useAccuracy = () => useQuery({ queryKey: ["accuracy"], queryFn: api.accuracy });
export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: api.status, refetchInterval: REFRESH_MS });

// The forecast calls the weather service, so it is not refreshed automatically.
export const useForecast = (temp?: number) =>
  useQuery({ queryKey: ["forecast", temp], queryFn: () => api.forecast(temp), staleTime: 5 * 60_000 });

/** After any change, reload everything except the forecast. */
function useRefreshLists() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ predicate: (query) => query.queryKey[0] !== "forecast" });
}

export function usePlanOrders() {
  return useMutation({ mutationFn: api.planOrders, onSuccess: useRefreshLists() });
}

export function useDecideOrder() {
  return useMutation({
    mutationFn: ({ id, decision }: { id: number; decision: "approve" | "reject" }) => api.decideOrder(id, decision),
    onSuccess: useRefreshLists(),
  });
}

export function useDecideIncident() {
  return useMutation({ mutationFn: api.decideIncident, onSuccess: useRefreshLists() });
}

export function useSendSupplierEmail() {
  return useMutation({
    mutationFn: ({ supplierId, body }: { supplierId: number; body: string }) => api.sendSupplierEmail(supplierId, body),
    onSuccess: useRefreshLists(),
  });
}

export function useRunJob() {
  return useMutation({ mutationFn: api.runJob, onSuccess: useRefreshLists() });
}

export function useCheckInvoice() {
  return useMutation({
    mutationFn: ({ orderId, upload }: { orderId: number; upload: InvoiceUpload }) => api.checkInvoice(orderId, upload),
    onSuccess: useRefreshLists(),
  });
}

export function useSendClaim() {
  return useMutation({ mutationFn: api.sendClaim, onSuccess: useRefreshLists() });
}
