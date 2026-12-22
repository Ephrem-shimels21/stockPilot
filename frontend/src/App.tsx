import { useEffect, useState } from "react";
import { EmailLog } from "./components/EmailLog";
import { ForecastView } from "./components/ForecastView";
import { IncidentCard } from "./components/IncidentCard";
import { OrderCard } from "./components/OrderCard";
import { AgentPanel } from "./components/AgentPanel";
import { SupplierEmailForm } from "./components/SupplierEmailForm";
import { Button, Empty, ErrorText, Section } from "./components/ui";
import { money } from "./format";
import { useIncidents, useOrders, usePlanOrders } from "./queries";

const TABS = ["Today", "Forecast", "Emails"] as const;
type Tab = (typeof TABS)[number];

function Summary() {
  const orders = useOrders().data ?? [];
  const incidents = useIncidents().data ?? [];
  const waiting = orders.filter((o) => o.status === "draft").length;
  // A problem stops counting once its replacement order is approved.
  const unsolved = incidents.filter((i) => i.replacement_order?.status !== "approved");
  const atRisk = unsolved.reduce((sum, i) => sum + i.revenue_at_risk, 0);

  const stats = [
    { label: "Waiting for your approval", value: String(waiting) },
    { label: "Open supplier problems", value: String(unsolved.length) },
    { label: "Sales at risk", value: money(atRisk) },
  ];
  return (
    <dl className="grid grid-cols-3 gap-3">
      {stats.map((stat) => (
        <div key={stat.label} className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
          <dt className="text-xs text-slate-500">{stat.label}</dt>
          <dd className="text-xl font-semibold tabular-nums">{stat.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function TodayView() {
  const orders = useOrders();
  const incidents = useIncidents();
  const plan = usePlanOrders();
  // Drafts first, because they need the manager.
  const sortedOrders = [...(orders.data ?? [])].sort((a, b) => Number(b.status === "draft") - Number(a.status === "draft"));

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-6 lg:col-span-2">
        <Summary />

        <Section title="Supplier problems">
          <ErrorText error={incidents.error} />
          {incidents.data?.length === 0 && <Empty>No supplier problems. StockPilot is watching supplier replies.</Empty>}
          {incidents.data?.map((incident) => <IncidentCard key={incident.id} incident={incident} />)}
        </Section>

        <Section
          title="Orders"
          action={
            <Button onClick={() => plan.mutate()} disabled={plan.isPending}>
              {plan.isPending ? "Planning..." : "Plan tomorrow's orders"}
            </Button>
          }
        >
          <ErrorText error={plan.error ?? orders.error} />
          {orders.data?.length === 0 && <Empty>No orders yet. Plan tomorrow's orders to start.</Empty>}
          <div className="grid gap-3 md:grid-cols-2">
            {sortedOrders.map((order) => (
              <OrderCard key={order.id} order={order} />
            ))}
          </div>
        </Section>
      </div>

      <aside className="space-y-3">
        <AgentPanel />
        <SupplierEmailForm />
      </aside>
    </div>
  );
}

/** The open tab lives in the address (#forecast), so refreshing keeps your place. */
function useTab(): [Tab, (tab: Tab) => void] {
  const fromHash = () => TABS.find((t) => `#${t.toLowerCase()}` === window.location.hash) ?? "Today";
  const [tab, setTab] = useState<Tab>(fromHash);
  useEffect(() => {
    const onChange = () => setTab(fromHash());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return [tab, (next) => (window.location.hash = next.toLowerCase())];
}

export default function App() {
  const [tab, setTab] = useTab();

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4 md:p-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">StockPilot</h1>
          <p className="text-sm text-slate-500">AI purchasing manager for your restaurant</p>
        </div>
        <nav className="flex gap-1 rounded-lg bg-slate-200 p-1">
          {TABS.map((name) => (
            <button
              key={name}
              onClick={() => setTab(name)}
              className={`rounded-md px-3 py-1 text-sm font-medium ${tab === name ? "bg-white shadow-sm" : "text-slate-600"}`}
            >
              {name}
            </button>
          ))}
        </nav>
      </header>

      {tab === "Today" && <TodayView />}
      {tab === "Forecast" && <ForecastView />}
      {tab === "Emails" && (
        <Section title="Supplier emails">
          <EmailLog />
        </Section>
      )}
    </div>
  );
}
