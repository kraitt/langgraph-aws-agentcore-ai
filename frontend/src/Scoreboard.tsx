import type { Evaluation } from "./api";
import { listEvaluations } from "./api";
import {
  cost,
  duration,
  effortLabels,
  gradeOf,
  evaluationSet,
  money,
  percent,
  runStatusLabels,
} from "./format";
import { StartEvaluation } from "./StartEvaluation";
import { Empty, Loading, PageHeader } from "./ui";
import { Unreachable } from "./Unreachable";
import { usePolling } from "./usePolling";

export function RunStatusPill({
  status,
}: Readonly<{ status: Evaluation["status"] }>) {
  return (
    <span className={`pill run-${status}`}>{runStatusLabels[status]}</span>
  );
}

function EvaluationRow({ evaluation }: Readonly<{ evaluation: Evaluation }>) {
  const { measures } = evaluation;
  return (
    <tr>
      <td className="evaluation-name">
        <a href={`#/scoreboard/${evaluation.run_id}`}>
          Evaluation {evaluation.number}
        </a>
        <span className="muted model">
          Version {evaluation.version}: {evaluation.model},{" "}
          {effortLabels[evaluation.reasoning_effort]}
        </span>
      </td>
      <td>
        {evaluationSet(evaluation)}
        {evaluation.not_completed > 0 && (
          <span className="muted model">
            {evaluation.not_completed} not completed
          </span>
        )}
      </td>
      <td className="amount">{evaluation.concurrency}</td>
      <td>
        <RunStatusPill status={evaluation.status} />
      </td>
      <td className="amount">{percent(measures.decision_accuracy)}</td>
      <td className="amount">{percent(measures.accuracy)}</td>
      <td className="amount">{gradeOf(measures.grade)}</td>
      <td className="amount">{money(measures.cost_of_mistakes)}</td>
      <td className="amount">{percent(measures.straight_through)}</td>
      <td className="amount">{cost(evaluation.cost)}</td>
      <td className="amount">{cost(evaluation.judge_cost)}</td>
      <td className="amount">{cost(measures.cost_per_claim)}</td>
      <td className="amount">{duration(measures.seconds_per_claim)}</td>
      <td className="amount">
        {measures.run_seconds !== null && duration(measures.run_seconds)}
      </td>
    </tr>
  );
}

function Evaluations({ evaluations }: Readonly<{ evaluations: Evaluation[] }>) {
  if (evaluations.length === 0) {
    return (
      <Empty>
        No evaluations yet. Start one above to score the agent against our
        handlers.
      </Empty>
    );
  }
  return (
    <div className="panel table-panel evaluations">
      <table aria-label="The evaluations">
        <thead>
          <tr>
            <th scope="col">Evaluation</th>
            <th scope="col">Set</th>
            <th scope="col" className="amount">
              Agents at once
            </th>
            <th scope="col">Status</th>
            <th scope="col" className="amount">
              Decision accuracy
            </th>
            <th scope="col" className="amount">
              Accuracy
            </th>
            <th scope="col" className="amount">
              Grade
            </th>
            <th scope="col" className="amount">
              Cost of mistakes
            </th>
            <th scope="col" className="amount">
              Straight through
            </th>
            <th scope="col" className="amount">
              Total processing cost
            </th>
            <th scope="col" className="amount">
              The judge&apos;s cost
            </th>
            <th scope="col" className="amount">
              Cost per claim
            </th>
            <th scope="col" className="amount">
              Time per claim
            </th>
            <th scope="col" className="amount">
              Run time
            </th>
          </tr>
        </thead>
        <tbody>
          {evaluations.map((evaluation) => (
            <EvaluationRow key={evaluation.run_id} evaluation={evaluation} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The evaluations, newest first, with the measures from our team's labs. */
export function Scoreboard() {
  const { data: evaluations, failed, refresh } = usePolling(listEvaluations);
  return (
    <section className="page">
      <PageHeader
        title="Evaluations"
        lede="Each evaluation of the agent against our handlers' decisions, newest first, with the measures from our team's labs. Open one to see each claim."
      />
      {failed && <Unreachable />}
      <StartEvaluation
        latest={
          evaluations?.find(({ status }) => status === "running") ??
          evaluations?.[0]
        }
        onChange={refresh}
      />
      {!evaluations && !failed && <Loading what="the evaluations" />}
      {evaluations && <Evaluations evaluations={evaluations} />}
    </section>
  );
}
