import type { Step } from "./api";
import { inWords } from "./format";
import { lookedUp, lookupIn, lower } from "./lookups";

function parse(content: string): unknown {
  try {
    return JSON.parse(content);
  } catch {
    return content;
  }
}

const show = (value: unknown) =>
  typeof value === "string" ? value : JSON.stringify(value, null, 2);

interface ToolCallProps {
  step: Step;
  again: boolean;
}

function ToolCall({ step, again }: Readonly<ToolCallProps>) {
  const inputs = parse(step.content);
  return (
    <>
      <span className="step-label">
        {again ? "Tried again: called" : "Called"} <code>{step.name}</code>
      </span>
      {inputs !== null && typeof inputs === "object" ? (
        <dl className="inputs">
          {Object.entries(inputs).map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{show(value)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <pre>{step.content}</pre>
      )}
    </>
  );
}

function ToolResult({ step }: Readonly<{ step: Step }>) {
  return (
    <details>
      <summary>
        {isError(step) ? "Error from" : "Result of"} <code>{step.name}</code>
      </summary>
      <pre>{show(parse(step.content))}</pre>
    </details>
  );
}

function LookupStep({ step }: Readonly<{ step: Step }>) {
  const lookup = lookupIn(step);
  const { sources } = lookup.answer;
  return (
    <>
      <span className="step-label">{lookedUp(lookup)}</span>
      <p className="step-source">
        From {inWords(sources.map(({ system }) => lower(system)))}
      </p>
      <details>
        <summary>What it found</summary>
        <pre>{show(lookup.answer)}</pre>
      </details>
    </>
  );
}

function MemorySearch({ step }: Readonly<{ step: Step }>) {
  const { query, found } = JSON.parse(step.content) as {
    query: string;
    found: string[];
  };
  return (
    <>
      <span className="step-label">Searched memory for “{query}”</span>
      {found.length === 0 && <p className="muted">Nothing found.</p>}
      {found.map((memory) => (
        <p key={memory}>{memory}</p>
      ))}
    </>
  );
}

function MemorySave({ step }: Readonly<{ step: Step }>) {
  const { claim, decision } = JSON.parse(step.content) as {
    claim: string;
    decision: string;
  };
  return (
    <>
      <span className="step-label">Saved to memory</span>
      <p>{claim}</p>
      <p>{decision}</p>
    </>
  );
}

function Refusal({ step }: Readonly<{ step: Step }>) {
  const { by, reason } = JSON.parse(step.content) as {
    by: string;
    reason: string;
  };
  return (
    <>
      <span className="step-label">
        {by.charAt(0).toUpperCase() + by.slice(1)} refused{" "}
        <code>{step.name}</code>
      </span>
      <p>{reason}</p>
    </>
  );
}

/** Whether a call is the agent's next attempt at what it was last refused. */
function isNextAttempt(steps: Step[], index: number) {
  const { kind, name } = steps[index];
  const earlier = steps
    .slice(0, index)
    .findLast(
      (step) =>
        step.name === name &&
        (step.kind === "refusal" || step.kind === "tool_result"),
    );
  return kind === "tool_call" && earlier?.kind === "refusal";
}

const isError = (step: Step) =>
  step.kind === "tool_result" && step.content.startsWith("Error");

function Message({ label, step }: Readonly<{ label: string; step: Step }>) {
  return (
    <>
      <span className="step-label">{label}</span>
      <p>{step.content}</p>
    </>
  );
}

function StepBody({ step, again }: Readonly<ToolCallProps>) {
  switch (step.kind) {
    case "tool_call":
      return <ToolCall step={step} again={again} />;
    case "tool_result":
      return <ToolResult step={step} />;
    case "lookup":
      return <LookupStep step={step} />;
    case "memory_search":
      return <MemorySearch step={step} />;
    case "memory_save":
      return <MemorySave step={step} />;
    case "refusal":
      return <Refusal step={step} />;
    case "send_back":
      return <Message label={`Sent back by ${step.name}`} step={step} />;
    case "error":
      return <Message label="This attempt failed" step={step} />;
    case "message": {
      const checked = step.name === "security_check";
      return (
        <Message label={checked ? "Security check" : "Agent"} step={step} />
      );
    }
  }
}

export function Steps({ steps }: Readonly<{ steps: Step[] }>) {
  return (
    <section className="panel" aria-labelledby="steps-heading">
      <h2 id="steps-heading">What the agent did</h2>
      {steps.length === 0 ? (
        <p className="muted">No steps yet.</p>
      ) : (
        <ol className="steps" aria-label="Steps">
          {steps.map((step, index) => (
            <li
              key={step.step_id}
              className={`step step-${step.kind}${isError(step) ? " step-error" : ""}`}
            >
              <StepBody step={step} again={isNextAttempt(steps, index)} />
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
