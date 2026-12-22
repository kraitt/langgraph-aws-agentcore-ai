import type { Run, RunStatus, RunSummary } from "./api";
import {
  agents,
  between,
  cost,
  date,
  duration,
  effortLabels,
  money,
  runStatusLabels,
  runStopped,
  time,
} from "./format";

function Settings({ run }: Readonly<{ run: Run }>) {
  const took = run.finished_at
    ? `Took ${duration(between(run.started_at, run.finished_at))}, against ${duration(run.seconds)} of the claims' times added up.`
    : `The claims' times so far add up to ${duration(run.seconds)}.`;
  return (
    <>
      <p className="muted">
        Started {date(run.started_at)}, {time(run.started_at)}, with{" "}
        {agents(run.concurrency)} at once, on {run.model} at{" "}
        {effortLabels[run.reasoning_effort]}.
      </p>
      <p className="muted">
        Model cost {cost(run.cost)}. {took}
      </p>
    </>
  );
}

function Summary({ summary }: Readonly<{ summary: RunSummary }>) {
  const held = summary.awaiting_sign_off
    .map((claim) => `${claim.claim_id} (${money(claim.payout)})`)
    .join(", ");
  return (
    <div className="run-summary">
      <h3>Summary</h3>
      <p>
        Approved {summary.approved}, declined {summary.declined} and referred{" "}
        {summary.referred}.
      </p>
      {held && <p>Waiting for a sign-off: {held}.</p>}
      {summary.left_for_handler.length > 0 && (
        <p>Left for a handler: {summary.left_for_handler.join(", ")}.</p>
      )}
      {summary.in_progress.length > 0 && (
        <p>Still in progress: {summary.in_progress.join(", ")}.</p>
      )}
    </div>
  );
}

function NoClaims({ status }: Readonly<{ status: RunStatus }>) {
  if (status === "stopped") return null;
  return (
    <p className="muted">
      {status === "running"
        ? "The dispatcher is listing the claims."
        : "There were no claims to work."}
    </p>
  );
}

/**
 * The latest dispatch: its settings, cost and time, and once finished its
 * summary. Its claims show in the queue's table, which Queue renders.
 */
export function RunPanel({ run }: Readonly<{ run: Run }>) {
  return (
    <section className="panel run" aria-labelledby="run-heading">
      <h2 id="run-heading">
        Dispatch {run.number}{" "}
        <span className={`pill run-${run.status}`}>
          {runStatusLabels[run.status]}
        </span>
      </h2>
      <Settings run={run} />
      {run.status === "stopped" && (
        <p>
          {runStopped("dispatch", run.stopped_because)} The next dispatch
          carries on with any claims left in progress.
        </p>
      )}
      {run.claims.length === 0 ? (
        <NoClaims status={run.status} />
      ) : (
        <p className="muted">
          Its claims are highlighted in the queue below, with each one&apos;s
          time and cost.
        </p>
      )}
      {run.summary && <Summary summary={run.summary} />}
    </section>
  );
}
