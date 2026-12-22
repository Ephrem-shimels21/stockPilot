import { day, money } from "../format";
import { useDecideOrder } from "../queries";
import type { Order } from "../types";
import { InvoicePanel } from "./InvoicePanel";
import { Badge, Button, Card, ErrorText } from "./ui";

function OrderStatus({ order }: { order: Order }) {
  if (order.status === "draft") return <Badge tone="amber">Waiting for you</Badge>;
  if (order.status === "rejected") return <Badge tone="gray">Rejected</Badge>;
  return <Badge tone="green">Approved{order.decided_by === "auto rule" ? " automatically" : ""}</Badge>;
}

export function OrderCard({ order }: { order: Order }) {
  const decide = useDecideOrder();
  const choose = (decision: "approve" | "reject") => decide.mutate({ id: order.id, decision });

  return (
    <Card>
      <header className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{order.supplier}</h3>
          <p className="text-sm text-slate-500">
            For {day(order.needed_for)} ·{" "}
            {order.expected_total < order.total ? (
              <>
                {money(order.expected_total)} expected <s>{money(order.total)} ordered</s>
              </>
            ) : (
              money(order.total)
            )}
          </p>
        </div>
        <OrderStatus order={order} />
      </header>
      {order.status === "approved" && (
        <div className="mt-2 flex gap-1.5">
          <Badge tone={order.emailed ? "green" : "gray"}>{order.emailed ? "Emailed to supplier" : "Email waiting"}</Badge>
          <Badge tone={order.in_calendar ? "green" : "gray"}>{order.in_calendar ? "In calendar" : "Not in calendar yet"}</Badge>
        </div>
      )}

      <ul className="mt-3 divide-y divide-slate-100">
        {order.lines.map((line) => (
          <li key={line.ingredient} className="py-2 text-sm">
            <div className="flex justify-between gap-3">
              <span>
                {line.quantity} {line.unit} {line.ingredient}
              </span>
              <span className="tabular-nums">{money(line.quantity * line.unit_price)}</span>
            </div>
            <p className="text-xs text-slate-500">{line.reason}</p>
            {line.missing > 0 && (
              <p className="mt-1 text-xs font-medium text-red-700">
                Supplier cannot deliver {line.missing} {line.unit}
              </p>
            )}
          </li>
        ))}
      </ul>

      {order.status === "draft" && (
        <div className="mt-3 flex gap-2">
          <Button onClick={() => choose("approve")} disabled={decide.isPending}>
            Approve {money(order.total)}
          </Button>
          <Button variant="secondary" onClick={() => choose("reject")} disabled={decide.isPending}>
            Reject
          </Button>
        </div>
      )}
      <ErrorText error={decide.error} />
      {order.status === "approved" && <InvoicePanel order={order} />}
    </Card>
  );
}
