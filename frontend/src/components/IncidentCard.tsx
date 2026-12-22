import { day, money } from "../format";
import { useDecideIncident } from "../queries";
import type { Incident, Quote } from "../types";
import { OrderCard } from "./OrderCard";
import { Badge, Button, Card, ErrorText } from "./ui";

const INCIDENT_STATUS: Record<Incident["status"], { label: string; tone: "amber" | "green" | "red" | "blue" }> = {
  collecting_quotes: { label: "Asking other suppliers", tone: "blue" },
  recommended: { label: "Replacement found", tone: "green" },
  no_offer: { label: "No supplier can help", tone: "red" },
  no_alternative: { label: "No other supplier sells this", tone: "red" },
};

function QuoteRow({ quote }: { quote: Quote }) {
  const text: Record<Quote["status"], string> = {
    requested: "Waiting for reply",
    price_asked: "Said yes, asked for price",
    offered: quote.unit_price === null ? "Offered" : `Offers ${money(quote.unit_price)}`,
    declined: "Cannot supply",
    no_price: "Gave no price",
  };
  const tone = quote.status === "offered" ? "green" : quote.status === "declined" || quote.status === "no_price" ? "gray" : "blue";
  return (
    <li className="flex items-center justify-between py-1.5 text-sm">
      <span>{quote.supplier}</span>
      <Badge tone={tone}>{text[quote.status]}</Badge>
    </li>
  );
}

export function IncidentCard({ incident }: { incident: Incident }) {
  const decide = useDecideIncident();
  const status = INCIDENT_STATUS[incident.status];
  const hasOffer = incident.quotes.some((q) => q.status === "offered");

  return (
    <Card className="border-l-4 border-l-red-400">
      <header className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">
            {incident.supplier} cannot deliver {incident.missing_quantity} {incident.unit} {incident.ingredient}
          </h3>
          <p className="text-sm text-slate-500">Needed {day(incident.needed_for)}</p>
        </div>
        <Badge tone={status.tone}>{status.label}</Badge>
      </header>

      <div className="mt-3 rounded-lg bg-red-50 p-3 text-sm">
        <p className="font-medium text-red-800">{money(incident.revenue_at_risk)} of sales at risk</p>
        <p className="text-red-700">{incident.impact}</p>
      </div>

      {incident.quotes.length > 0 && (
        <div className="mt-3">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Other suppliers</h4>
          <ul className="divide-y divide-slate-100">
            {incident.quotes.map((quote) => (
              <QuoteRow key={quote.supplier} quote={quote} />
            ))}
          </ul>
        </div>
      )}

      {incident.status === "collecting_quotes" && (
        <div className="mt-3">
          <Button variant="secondary" onClick={() => decide.mutate(incident.id)} disabled={!hasOffer || decide.isPending}>
            Decide now with the offers so far
          </Button>
          <ErrorText error={decide.error} />
        </div>
      )}

      {incident.replacement_order && (
        <div className="mt-4">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Recommended replacement</h4>
          <OrderCard order={incident.replacement_order} />
        </div>
      )}
    </Card>
  );
}
