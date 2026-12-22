// Check a supplier's invoice against the order: paste the text, or attach a photo or PDF.
import { useState, type ChangeEvent } from "react";
import { money } from "../format";
import { useCheckInvoice, useSendClaim } from "../queries";
import type { Invoice, Order } from "../types";
import { Badge, Button, ErrorText } from "./ui";

const FILE_TYPES = "image/png,image/jpeg,image/webp,application/pdf";
const MAX_BYTES = 5 * 1024 * 1024;

/**
 * A realistic demo invoice for this order: everything billed as ordered (even what never
 * arrived), and one item that did arrive charged 10% more than agreed.
 */
function exampleInvoice(order: Order): string {
  const arrived = order.lines.filter((line) => line.missing < line.quantity);
  const dearer = arrived[arrived.length - 1]?.ingredient;
  const rows = order.lines.map((line) => {
    const price = line.ingredient === dearer ? line.unit_price * 1.1 : line.unit_price;
    return { text: `${line.ingredient}  ${line.quantity} ${line.unit}  x $${price.toFixed(2)}`, amount: line.quantity * price };
  });
  const total = rows.reduce((sum, row) => sum + row.amount, 0);
  return [
    `INVOICE - ${order.supplier}`,
    `Invoice no. INV-${1000 + order.id}`,
    "",
    ...rows.map((row) => `${row.text}  = $${row.amount.toFixed(2)}`),
    "",
    `TOTAL DUE: $${total.toFixed(2)}`,
  ].join("\n");
}

/** Reads a file as base64 without the "data:...;base64," prefix. */
function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(new Error("Could not read the file"));
    reader.readAsDataURL(file);
  });
}

function InvoiceResult({ invoice, supplier }: { invoice: Invoice; supplier: string }) {
  const claim = useSendClaim();
  return (
    <div className="mt-3 space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {invoice.overcharge > 0 ? (
          <Badge tone="red">Overcharged {money(invoice.overcharge)}</Badge>
        ) : (
          <Badge tone="green">Invoice matches the order</Badge>
        )}
        <span className="text-slate-500">
          Billed {money(invoice.billed_total)} · expected {money(invoice.expected_total)}
        </span>
      </div>
      {invoice.findings.length > 0 && (
        <ul className="space-y-1">
          {invoice.findings.map((finding, index) => (
            <li key={index} className="flex justify-between gap-3 rounded-lg bg-amber-50 px-2 py-1">
              <span>
                <span className="font-medium">{finding.item}:</span> {finding.problem}
              </span>
              {finding.extra_cost > 0 && <span className="shrink-0 font-medium tabular-nums">+{money(finding.extra_cost)}</span>}
            </li>
          ))}
        </ul>
      )}
      {invoice.overcharge > 0 &&
        (invoice.claim_sent ? (
          <Badge tone="blue">Claim email sent to {supplier}</Badge>
        ) : (
          <Button onClick={() => claim.mutate(invoice.id)} disabled={claim.isPending}>
            Ask {supplier} to correct it ({money(invoice.overcharge)})
          </Button>
        ))}
      <ErrorText error={claim.error} />
    </div>
  );
}

export function InvoicePanel({ order }: { order: Order }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const check = useCheckInvoice();

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0] ?? null;
    const tooBig = chosen !== null && chosen.size > MAX_BYTES;
    setFileError(tooBig ? "The file is larger than 5 MB" : null);
    setFile(tooBig ? null : chosen);
  }

  async function submit() {
    const upload = file ? { text, file_base64: await readAsBase64(file), mime_type: file.type } : { text };
    check.mutate({ orderId: order.id, upload });
  }

  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      {order.invoice && <InvoiceResult invoice={order.invoice} supplier={order.supplier} />}
      {!open ? (
        <button className="mt-2 text-sm font-medium text-emerald-700 hover:underline" onClick={() => setOpen(true)}>
          {order.invoice ? "Check another invoice" : "Check the invoice"}
        </button>
      ) : (
        <div className="mt-2 space-y-2">
          <textarea
            className="w-full rounded-lg border border-slate-300 px-2 py-1.5 font-mono text-xs"
            rows={5}
            maxLength={20000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste the invoice text here, or attach a photo or PDF below"
          />
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input type="file" accept={FILE_TYPES} onChange={chooseFile} className="max-w-56" />
            <button className="text-slate-600 underline" onClick={() => setText(exampleInvoice(order))}>
              Use an example invoice
            </button>
          </div>
          {fileError && <p className="text-xs text-red-700">{fileError}</p>}
          <div className="flex gap-2">
            <Button onClick={submit} disabled={check.isPending || (!text.trim() && !file)}>
              {check.isPending ? "Gemini is reading it..." : "Check invoice"}
            </Button>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Close
            </Button>
          </div>
          <ErrorText error={check.error} />
        </div>
      )}
    </div>
  );
}
