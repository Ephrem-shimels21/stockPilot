// Lets you play a supplier and "send" StockPilot an email. Once Gmail is
// connected, real replies arrive on their own and this stays as a backup for demos.
import { useState, type FormEvent } from "react";
import { useSendSupplierEmail, useSuppliers } from "../queries";
import { Button, Card, ErrorText } from "./ui";

const EXAMPLES = [
  "Sorry, no chicken tomorrow.",
  "Yes, we can deliver the chicken tomorrow.",
  "Sure, 7.20 a kilo.",
  "Sorry, we are out of chicken this week.",
];

export function SupplierEmailForm() {
  const suppliers = useSuppliers();
  const send = useSendSupplierEmail();
  const [supplierId, setSupplierId] = useState<number | "">("");
  const [body, setBody] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    if (supplierId === "" || !body.trim()) return;
    send.mutate({ supplierId, body: body.trim() }, { onSuccess: () => setBody("") });
  }

  return (
    <Card>
      <h3 className="font-semibold">Pretend to be a supplier</h3>
      <p className="text-sm text-slate-500">Backup for demos: send StockPilot an email as if it came from a supplier. With Gmail connected, just reply to the real emails instead.</p>

      <form onSubmit={submit} className="mt-3 space-y-3">
        <label className="block text-sm">
          <span className="font-medium">From</span>
          <select
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5"
            value={supplierId}
            onChange={(e) => setSupplierId(e.target.value === "" ? "" : Number(e.target.value))}
            required
          >
            <option value="">Choose a supplier</option>
            {suppliers.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>

        <label className="block text-sm">
          <span className="font-medium">Message</span>
          <textarea
            className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5"
            rows={3}
            maxLength={5000}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Write it like a real supplier would"
            required
          />
        </label>

        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => setBody(example)}
              className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-200"
            >
              {example}
            </button>
          ))}
        </div>

        <Button type="submit" disabled={send.isPending || supplierId === "" || !body.trim()}>
          {send.isPending ? "Gemini is reading it..." : "Send email"}
        </Button>
      </form>

      {send.data && <p className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{send.data.note}</p>}
      <ErrorText error={send.error} />
    </Card>
  );
}
