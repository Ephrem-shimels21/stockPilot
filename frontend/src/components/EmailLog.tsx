import { time } from "../format";
import { useEmails } from "../queries";
import { Badge, Empty, ErrorText } from "./ui";

const STATUS_TONE: Record<string, "green" | "amber" | "red" | "gray" | "blue"> = {
  handled: "green",
  sent: "green",
  queued: "amber",
  failed: "red",
  unmatched: "gray",
  new: "blue",
};

export function EmailLog() {
  const emails = useEmails();
  if (emails.error) return <ErrorText error={emails.error} />;
  if (!emails.data?.length) return <Empty>No emails yet.</Empty>;

  return (
    <ul className="space-y-2">
      {emails.data.map((email) => (
        <li key={email.id} className="rounded-xl border border-slate-200 bg-white p-3 text-sm shadow-sm">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium">
              {email.direction === "in" ? `From ${email.supplier}` : `To ${email.supplier}`}
            </span>
            <span className="flex items-center gap-2">
              <Badge tone={STATUS_TONE[email.status] ?? "gray"}>{email.status}</Badge>
              <span className="text-xs text-slate-400">{time(email.created_at)}</span>
            </span>
          </div>
          {email.subject && <p className="text-slate-700">{email.subject}</p>}
          <p className="whitespace-pre-line text-slate-500">{email.body}</p>
        </li>
      ))}
    </ul>
  );
}
