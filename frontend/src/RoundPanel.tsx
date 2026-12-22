import type { Evaluation, Handler, Round } from "./api";
import { cost, evaluationSet, money, percent, when } from "./format";
import {
  isOpen,
  outcome,
  roundBadges,
  roundStages,
  stageLabels,
  stageOf,
  verdictBadges,
  whereRoundIs,
} from "./round";
import { RunStatusPill } from "./Scoreboard";
import { StatusBadge } from "./ui";

/** The open or newest round: its status, where it has got to or how it ended,
 * who started it, its recipe, the version it tried, its cost against its limit,
 * and its evaluations. */
export function RoundPanel({
  round,
  evaluations,
  handlers,
}: Readonly<{ round: Round; evaluations: Evaluation[]; handlers: Handler[] }>) {
  return (
    <section className="panel" aria-labelledby="round-title">
      <div className="title-row">
        <h2 id="round-title">Round {round.number}</h2>
        <StatusBadge {...roundBadges[round.status]} />
        {round.verdict && <StatusBadge {...verdictBadges[round.verdict]} />}
      </div>
      {isOpen(round) ? (
        <RoundProgress round={round} />
      ) : (
        <p className="round-outcome">{outcome(round, handlers)}</p>
      )}
      <dl className="facts across">
        <div>
          <dt>Started</dt>
          <dd>
            {round.started_by_name ? `${round.started_by_name}, ` : ""}
            {when(round.started_at)}
          </dd>
        </div>
        <div>
          <dt>Recipe</dt>
          <dd>Recipe {round.recipe_version}</dd>
        </div>
        <div>
          <dt>Version tried</dt>
          {round.version_tried === null ? (
            <dd className="muted">None yet</dd>
          ) : (
            <dd>
              <a href="#/configuration">Version {round.version_tried}</a>
            </dd>
          )}
        </div>
        <div>
          <dt>Cost</dt>
          <dd>
            {cost(round.cost)} of {money(round.settings.round_spending_limit)}
          </dd>
        </div>
      </dl>
      <RoundEvaluations evaluations={evaluations} />
    </section>
  );
}

/** Where a round has got to: its stages in order, those behind it done, the one
 * it's at with how far it has got, and those ahead to come. The improver may go
 * back to work after a rejection, which shows as the improver working again. */
function RoundProgress({ round }: Readonly<{ round: Round }>) {
  const stage = stageOf(round);
  const at = stage === null ? -1 : roundStages.indexOf(stage);
  return (
    <ol className="round-progress" aria-label="Where the round has got to">
      {roundStages.map((name, index) => {
        const where = whereStageIs(index, at);
        return (
          <li
            key={name}
            className={`stage stage-${where}`}
            aria-current={where === "current" ? "step" : undefined}
          >
            <span className="stage-mark" aria-hidden="true" />
            <span>
              {where === "current" ? whereRoundIs(round) : stageLabels[name]}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function whereStageIs(index: number, at: number) {
  if (index < at) return "done";
  return index === at ? "current" : "ahead";
}

function RoundEvaluations({
  evaluations,
}: Readonly<{ evaluations: Evaluation[] }>) {
  if (evaluations.length === 0) return null;
  return (
    <div className="table-scroll">
      <table>
        <caption className="muted">The round&apos;s evaluations</caption>
        <thead>
          <tr>
            <th scope="col">Evaluation</th>
            <th scope="col" className="amount">
              Version
            </th>
            <th scope="col">Set</th>
            <th scope="col">Status</th>
            <th scope="col" className="amount">
              Accuracy
            </th>
          </tr>
        </thead>
        <tbody>
          {evaluations.map((evaluation) => (
            <tr key={evaluation.run_id}>
              <td>
                <a href={`#/scoreboard/${evaluation.run_id}`}>
                  Evaluation {evaluation.number}
                </a>
              </td>
              <td className="amount">{evaluation.version}</td>
              <td className="nowrap">{evaluationSet(evaluation)}</td>
              <td>
                <RunStatusPill status={evaluation.status} />
              </td>
              <td className="amount">
                {percent(evaluation.measures.accuracy)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
