// Shows what the agent is connected to and what it did last, with "Run now" buttons.
import { time } from "../format";
import { useRunJob, useStatus } from "../queries";
import type { JobRun } from "../types";
import { Badge, Button, Card, ErrorText } from "./ui";

const JOB_LABELS = {
  sync: { title: "Email & calendar sync", when: "every minute", button: "Sync now" },
  plan: { title: "Order planning", when: "every morning", button: "Plan now" },
} as const;

function LastRun({ run }: { run: JobRun | null }) {
  if (!run) return <p className="text-xs text-slate-500">Not run yet</p>;
  return (
    <p className={`text-xs ${run.ok ? "text-slate-500" : "text-red-700"}`}>
      {time(run.finished_at ?? run.started_at)}: {run.summary}
    </p>
  );
}

export function AgentPanel() {
  const status = useStatus();
  const runJob = useRunJob();
  const data = status.data;

  return (
    <Card>
      <h3 className="font-semibold">Agent</h3>
      {data && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Badge tone={data.google_connected ? "green" : "red"}>
            {data.google_connected ? "Gmail & Calendar connected" : "Google not connected"}
          </Badge>
          <Badge tone={data.gemini_configured ? "green" : "red"}>
            {data.gemini_configured ? "Gemini ready" : "Gemini key missing"}
          </Badge>
          <Badge tone={data.scheduler_on ? "green" : "gray"}>{data.scheduler_on ? "Runs on its own" : "Scheduler off"}</Badge>
        </div>
      )}
      {data && !data.google_connected && (
        <p className="mt-2 text-xs text-slate-500">
          Connect once from the backend folder: <code className="rounded bg-slate-100 px-1">python -m app.google_login</code>
        </p>
      )}

      <ul className="mt-3 space-y-3">
        {(["sync", "plan"] as const).map((name) => (
          <li key={name}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium">
                {JOB_LABELS[name].title} <span className="font-normal text-slate-500">({JOB_LABELS[name].when})</span>
              </span>
              <Button
                variant="secondary"
                onClick={() => runJob.mutate(name)}
                disabled={runJob.isPending}
                className="shrink-0 px-2 py-1 text-xs"
              >
                {runJob.isPending && runJob.variables === name ? "Running..." : JOB_LABELS[name].button}
              </Button>
            </div>
            <LastRun run={data?.jobs[name] ?? null} />
          </li>
        ))}
      </ul>
      <ErrorText error={status.error ?? runJob.error} />
    </Card>
  );
}
