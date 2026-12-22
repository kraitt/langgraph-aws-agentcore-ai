import { useEffect, useId, useState } from "react";
import type { CopilotStep } from "./conversation";
import { kindLabels } from "./conversation";
import { KindIcon } from "./CopilotIcons";
import { between, duration } from "./format";

/** The time now, ticking each second while it's needed. */
function useNow(ticking: boolean) {
  const [now, setNow] = useState(() => new Date().toISOString());
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => {
      setNow(new Date().toISOString());
    }, 1000);
    return () => {
      clearInterval(timer);
    };
  }, [ticking]);
  return now;
}

function Working({ since }: Readonly<{ since: string }>) {
  const now = useNow(true);
  const seconds = Math.max(0, Math.floor(between(since, now)));
  return (
    <span className="card-state">
      <span className="spinner" aria-hidden="true" />
      <span className="visually-hidden">Working, </span>
      {seconds} s
    </span>
  );
}

function State({ step }: Readonly<{ step: CopilotStep }>) {
  switch (step.state) {
    case "working":
      return <Working since={step.started_at} />;
    case "done":
      return <span className="card-state">{duration(step.seconds ?? 0)}</span>;
    case "refused":
      return <span className="card-state card-problem">Refused</span>;
    case "failed":
      return <span className="card-state card-problem">Failed</span>;
    case "stopped":
      return <span className="card-state">Stopped</span>;
  }
}

/** What came back, set out when it's JSON. */
function readable(output: string) {
  try {
    return JSON.stringify(JSON.parse(output), null, 2);
  } catch {
    return output;
  }
}

function Opened({ step, id }: Readonly<{ step: CopilotStep; id: string }>) {
  return (
    <div className="card-body" id={id}>
      <h4>Asked</h4>
      <pre>{JSON.stringify(step.inputs, null, 2)}</pre>
      <h4>Came back</h4>
      {step.output ? (
        <pre>{readable(step.output)}</pre>
      ) : (
        <p className="muted">Nothing yet.</p>
      )}
      {step.sources.length > 0 && (
        <ul className="card-sources" aria-label="Sources">
          {step.sources.map((source) => (
            <li key={source.file}>
              <span className="mono">{source.file}</span>, owned by{" "}
              {source.owner}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A tool the Copilot called: its kind, its name and main input, and its state,
 * which opens to show what was asked and what came back. */
export function StepCard({ step }: Readonly<{ step: CopilotStep }>) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const problem = step.state === "refused" || step.state === "failed";
  return (
    <li className={`card card-${step.kind} card-${step.state}`}>
      <button
        type="button"
        className="card-head"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => {
          setOpen(!open);
        }}
      >
        <KindIcon kind={step.kind} />
        <span className="visually-hidden">{kindLabels[step.kind]}: </span>
        <span className="card-call">
          <span className="card-name">{step.name}</span> {step.main_input}
        </span>
        <State step={step} />
      </button>
      {problem && step.reason && <p className="card-reason">{step.reason}</p>}
      {open && <Opened step={step} id={id} />}
    </li>
  );
}
