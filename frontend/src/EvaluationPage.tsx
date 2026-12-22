import { useCallback } from "react";
import type { Decision, RunStatus, ScoredClaim, ScoredEvaluation } from "./api";
import { getEvaluation } from "./api";
import {
  agents,
  cost,
  date,
  decisionLabels,
  duration,
  effortLabels,
  evaluationSet,
  gradeOf,
  money,
  notCompleted,
  percent,
  runStopped,
  time,
  yesOrNo,
} from "./format";
import { StatusPill } from "./Queue";
import { RunStatusPill } from "./Scoreboard";
import { Loading, PageHeader } from "./ui";
import { usePolling } from "./usePolling";

/** A decision with its payout, such as Approved $250.00. */
function decided(decision: Decision, payout: number) {
  const label = decisionLabels[decision];
  return decision === "approve" ? `${label} ${money(payout)}` : label;
}

function Measures({ evaluation }: Readonly<{ evaluation: ScoredEvaluation }>) {
  const { measures } = evaluation;
  const tiles = [
    [percent(measures.decision_accuracy), "Decision accuracy"],
    [percent(measures.accuracy), "Accuracy"],
    [gradeOf(measures.grade), "Average grade"],
    [money(measures.cost_of_mistakes), "Cost of mistakes"],
    [percent(measures.straight_through), "Straight through"],
    [cost(evaluation.cost), "Total processing cost"],
    [cost(measures.cost_per_claim), "Model cost per claim"],
    [cost(evaluation.judge_cost), "The judge's cost"],
    [duration(measures.seconds_per_claim), "Time per claim"],
    [
      measures.run_seconds === null
        ? "Not finished"
        : duration(measures.run_seconds),
      "Time for the whole run",
    ],
  ];
  return (
    <ul className="panel measures" aria-label="Measures">
      {tiles.map(([value, label]) => (
        <li key={label}>
          <span className="value">{value}</span>
          <span>{label}</span>
        </li>
      ))}
    </ul>
  );
}

const results = {
  right: { label: "Right", pill: "pill right", row: undefined },
  miss: { label: "Miss", pill: "pill miss", row: "miss" },
  none: { label: "N/A", pill: "pill", row: undefined },
};

const unworked = (claim: ScoredClaim) =>
  claim.status === "waiting" || claim.status === "in_progress";

/** A claim's result, which it has none of until it's worked, or once the evaluation
 * finishes without completing it. One left undecided when the evaluation is stopped
 * counts as a referral. */
function resultOf(claim: ScoredClaim, evaluation: RunStatus) {
  if (evaluation !== "stopped" && unworked(claim)) {
    return results.none;
  }
  return claim.right ? results.right : results.miss;
}

function ClaimRow({
  claim,
  evaluation,
}: Readonly<{ claim: ScoredClaim; evaluation: RunStatus }>) {
  const result = resultOf(claim, evaluation);
  return (
    <tr className={result.row}>
      <td className="nowrap">
        <a href={`#/claims/${claim.claim_id}`}>{claim.claim_id}</a>
      </td>
      <td>
        {evaluation === "finished" && unworked(claim) ? (
          <span className="pill">Not completed</span>
        ) : (
          <StatusPill status={claim.status} />
        )}
      </td>
      <td>
        {claim.decision && claim.payout !== null
          ? decided(claim.decision, claim.payout)
          : "Not decided"}
      </td>
      <td>{decided(claim.handler_decision, claim.handler_payout)}</td>
      <td>
        <span className={result.pill}>{result.label}</span>
      </td>
      <td className="amount">
        {claim.grade
          ? `${claim.grade.letter} ${claim.grade.score.toFixed(2)}`
          : "Not graded"}
      </td>
      <td>{claim.grade && yesOrNo(claim.grade.same_grounds)}</td>
      <td>{claim.grade && yesOrNo(claim.grade.same_section)}</td>
      <td className="amount">{money(claim.mistake_cost)}</td>
      <td className="amount">{duration(claim.seconds)}</td>
      <td className="amount">{cost(claim.cost)}</td>
      <td className="reason">{claim.reason}</td>
    </tr>
  );
}

function Claims({
  claims,
  evaluation,
}: Readonly<{ claims: ScoredClaim[]; evaluation: RunStatus }>) {
  return (
    <div className="panel table-panel">
      <table aria-label="The evaluation's claims">
        <thead>
          <tr>
            <th scope="col">Claim</th>
            <th scope="col">Status</th>
            <th scope="col">Agent&apos;s decision</th>
            <th scope="col">Handler&apos;s decision</th>
            <th scope="col">Result</th>
            <th scope="col" className="amount">
              Grade
            </th>
            <th scope="col">Same grounds</th>
            <th scope="col">Same section</th>
            <th scope="col" className="amount">
              Mistake cost
            </th>
            <th scope="col" className="amount">
              Time
            </th>
            <th scope="col" className="amount">
              Cost
            </th>
            <th scope="col">Agent&apos;s reason</th>
          </tr>
        </thead>
        <tbody>
          {claims.map((claim) => (
            <ClaimRow
              key={claim.claim_id}
              claim={claim}
              evaluation={evaluation}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One evaluation: its measures, and each claim beside the handler's decision. */
export function EvaluationPage({ runId }: Readonly<{ runId: string }>) {
  const load = useCallback(() => getEvaluation(runId), [runId]);
  const { data: evaluation, failed } = usePolling(load);
  return (
    <section className="page">
      <PageHeader
        title={
          evaluation ? `Evaluation ${String(evaluation.number)}` : "Evaluation"
        }
        badge={evaluation && <RunStatusPill status={evaluation.status} />}
        lede={
          evaluation ? (
            <>
              {evaluationSet(evaluation)}, with {agents(evaluation.concurrency)}{" "}
              at once, on version {evaluation.version}: {evaluation.model} at{" "}
              {effortLabels[evaluation.reasoning_effort]}. Started{" "}
              {date(evaluation.started_at)}, {time(evaluation.started_at)}. The
              judge is {evaluation.judge.model} at{" "}
              {effortLabels[evaluation.judge.reasoning_effort]}.
            </>
          ) : (
            "Its measures, and each claim beside our handler's decision."
          )
        }
      />
      {failed && (
        <p className="alert" role="alert">
          Evaluation {runId} can&apos;t be loaded. Check the link, and that the
          backend is running with <code>npm run dev</code>.
        </p>
      )}
      {!evaluation && !failed && <Loading what="the evaluation" />}
      {evaluation && (
        <>
          {evaluation.status === "stopped" && (
            <p>
              {runStopped("evaluation", evaluation.stopped_because)} It is
              scored on what the agent decided, and a claim it didn&apos;t
              decide counts as a referral.
            </p>
          )}
          {evaluation.not_completed > 0 && <p>{notCompleted(evaluation)}</p>}
          <Measures evaluation={evaluation} />
          <Claims claims={evaluation.claims} evaluation={evaluation.status} />
        </>
      )}
    </section>
  );
}
