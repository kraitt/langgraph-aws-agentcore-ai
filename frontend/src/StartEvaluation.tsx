import { useState } from "react";
import { AgentsAtOnce } from "./AgentsAtOnce";
import type { Evaluation, EvalSet } from "./api";
import { startEvaluation, stopEvaluation } from "./api";
import { evalSetLabels } from "./format";
import { ResetEvaluations } from "./ResetEvaluations";
import { useCancel } from "./useCancel";
import { useStart } from "./useStart";

interface ChoiceProps {
  name: string;
  label: string;
  checked: boolean;
  onChoose: () => void;
}

function Choice({ name, label, checked, onChoose }: Readonly<ChoiceProps>) {
  return (
    <label className="choice">
      <input type="radio" name={name} checked={checked} onChange={onChoose} />
      {label}
    </label>
  );
}

interface StartEvaluationProps {
  /** The evaluation that's running, or else the latest, if there is one. */
  latest?: Evaluation;
  /** Called once an evaluation has started, a stop was answered or all were reset. */
  onChange: () => void;
}

/** Start an evaluation of a set, whole or its five tiny claims, with N claim agents at
 * once, or stop the one that's running, with the same button. */
export function StartEvaluation({
  latest,
  onChange,
}: Readonly<StartEvaluationProps>) {
  const [evalSet, setEvalSet] = useState<EvalSet>("evaluation");
  const [tiny, setTiny] = useState(false);
  const [concurrency, setConcurrency] = useState("5");
  const start = useStart(() =>
    startEvaluation(evalSet, tiny, Number(concurrency)).then(onChange),
  );
  const {
    running,
    cancelling: stopping,
    cancel: stop,
    ...refused
  } = useCancel(latest, stopEvaluation, onChange);
  const error = running ? refused.error : start.error;

  return (
    <form
      className="panel start-form"
      aria-label="Start an evaluation"
      onSubmit={start.onSubmit}
    >
      <p className="muted">
        An evaluation works copies of a set&apos;s claims, which never show in
        the queue, and scores the agent&apos;s decisions against our
        handlers&apos; own.
      </p>
      <div className="start-form-fields">
        <fieldset>
          <legend>Set</legend>
          {(["evaluation", "held_out"] as const).map((choice) => (
            <Choice
              key={choice}
              name="eval-set"
              label={evalSetLabels[choice]}
              checked={evalSet === choice}
              onChoose={() => {
                setEvalSet(choice);
              }}
            />
          ))}
        </fieldset>
        <fieldset>
          <legend>Claims</legend>
          <Choice
            name="tiny"
            label="All 25 claims"
            checked={!tiny}
            onChoose={() => {
              setTiny(false);
            }}
          />
          <Choice
            name="tiny"
            label="The five tiny claims"
            checked={tiny}
            onChoose={() => {
              setTiny(true);
            }}
          />
        </fieldset>
        <AgentsAtOnce value={concurrency} onChange={setConcurrency} />
        {running ? (
          <button type="button" disabled={stopping} onClick={stop}>
            {stopping ? "Stopping…" : "Stop evaluation"}
          </button>
        ) : (
          <button type="submit" disabled={start.busy}>
            Start an evaluation
          </button>
        )}
        <ResetEvaluations onReset={onChange} />
      </div>
      {running && latest?.round_id && (
        <p className="muted">
          Evaluation {latest.number} is part of a round of improvement. Stopping
          it stops the round too, and rolls back any version the round is
          trying.
        </p>
      )}
      {start.started && !stopping && (running || !latest) && (
        <p role="status">
          The evaluation has started. It shows below as its claims are worked.
        </p>
      )}
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
