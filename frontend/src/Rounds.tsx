import type { Handler, Recipe, Round, RoundDecision, Scores } from "./api";
import { cost, money, percent, when } from "./format";
import {
  isOpen,
  kindOf,
  roundBadges,
  stoppedBecause,
  verdictBadges,
  whereRoundIs,
} from "./round";
import { DiffView, LineCounts, StatusBadge } from "./ui";

const HEADINGS: [string, string][] = [
  ["Round", ""],
  ["Recipe", ""],
  ["Version tried", ""],
  ["Held-out accuracy", "amount"],
  ["Held-out grade", "amount"],
  ["Verdict", ""],
  ["Cost", "amount"],
];

/** Every round, newest first: what it tried, the held-out scores before and
 * after, its verdict and why, and what it cost against its limit, with the
 * improver's reason and who approved or rejected what and when on a line of
 * its own beneath. */
export function Rounds({
  rounds,
  handlers,
}: Readonly<{ rounds: Round[]; handlers: Handler[] }>) {
  return (
    <section className="panel" aria-labelledby="rounds-title">
      <h2 id="rounds-title">Rounds</h2>
      {rounds.length === 0 ? (
        <p className="state">
          No rounds yet. Starting a round has the improver read the latest
          results and propose a change to the claim agent for a handler to
          approve.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="rounds">
            <thead>
              <tr>
                {HEADINGS.map(([heading, className]) => (
                  <th
                    key={heading}
                    scope="col"
                    className={className || undefined}
                  >
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            {rounds.map((round) => (
              <RoundRows
                key={round.round_id}
                round={round}
                handlers={handlers}
              />
            ))}
          </table>
        </div>
      )}
    </section>
  );
}

function RoundRows({
  round,
  handlers,
}: Readonly<{ round: Round; handlers: Handler[] }>) {
  return (
    <tbody>
      <tr>
        <td>
          <span className="nowrap">
            {round.number}
            <StatusBadge {...roundBadges[round.status]} />
          </span>
          {isOpen(round) && (
            <span className="round-stage">{whereRoundIs(round)}</span>
          )}
        </td>
        <td className="nowrap">Recipe {round.recipe_version}</td>
        {round.version_tried === null ? (
          <td className="muted">None</td>
        ) : (
          <td className="nowrap">
            <a href="#/configuration">Version {round.version_tried}</a>
          </td>
        )}
        <td className="amount">
          <BeforeAfter
            round={round}
            show={(scores) => percent(scores.accuracy)}
          />
        </td>
        <td className="amount">
          <BeforeAfter
            round={round}
            show={(scores) =>
              scores.grade === null ? "Not graded" : scores.grade.toFixed(2)
            }
          />
        </td>
        <td className="round-verdict">
          {round.verdict && (
            <>
              <StatusBadge {...verdictBadges[round.verdict]} />{" "}
              <span>{round.why}</span>
            </>
          )}
          {round.status === "stopped" && (
            <div className="muted">{stoppedBecause(round, handlers)}</div>
          )}
          {!round.verdict && round.status !== "stopped" && (
            <span className="muted">None</span>
          )}
        </td>
        <td className="amount">
          {cost(round.cost)} of {money(round.settings.round_spending_limit)}
        </td>
      </tr>
      {(round.reason !== null || round.decisions.length > 0) && (
        <tr>
          <td colSpan={HEADINGS.length} className="round-details">
            <div>
              {round.reason && (
                <p>
                  <span className="muted">The improver&apos;s reason:</span>{" "}
                  {round.reason}
                </p>
              )}
              <Decisions decisions={round.decisions} />
            </div>
          </td>
        </tr>
      )}
    </tbody>
  );
}

/** A held-out score before the round's version and after it, each side on its
 * own, since a version the round couldn't afford to evaluate has no score
 * after. */
function BeforeAfter({
  round,
  show,
}: Readonly<{ round: Round; show: (scores: Scores) => string }>) {
  const { scores_before: before, scores_after: after } = round;
  if (!before && !after) return <span className="muted">None</span>;
  return (
    <>
      {before ? show(before) : "None"} to {after ? show(after) : "None"}
    </>
  );
}

function Decisions({ decisions }: Readonly<{ decisions: RoundDecision[] }>) {
  if (decisions.length === 0) return null;
  return (
    <ul className="decisions">
      {decisions.map((decision, index) => (
        // Decisions are only ever added, so each keeps its place.
        <li key={`${String(index)} ${decision.decided_at}`}>
          <span className="nowrap">
            {decision.handler_name ?? decision.handler_id}
          </span>{" "}
          {decision.decision === "approve" ? "approved" : "rejected"} the{" "}
          {kindOf(decision.tool)},{" "}
          <span className="nowrap">{when(decision.decided_at)}</span>
          {decision.reason && (
            <span className="muted">: {decision.reason}</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** The recipe's versions, newest first, each with what it changed. */
export function Recipes({
  recipes,
  rounds,
}: Readonly<{ recipes: Recipe[]; rounds: Round[] }>) {
  const current = Math.max(...recipes.map((recipe) => recipe.version));
  const proposedBy = (recipe: Recipe) => {
    const round = rounds.find((found) => found.round_id === recipe.round_id);
    return round ? `Round ${String(round.number)}` : "The claims team";
  };
  return (
    <section className="panel" aria-labelledby="recipes-title">
      <h2 id="recipes-title">Recipes</h2>
      <p className="muted">
        The steps the improver follows in each round. A round may propose a new
        recipe for the next.
      </p>
      <div className="table-scroll">
        <table className="rounds">
          <thead>
            <tr>
              <th scope="col">Recipe</th>
              <th scope="col">What changed</th>
              <th scope="col">Reason</th>
              <th scope="col">Proposed by</th>
              <th scope="col">Approved</th>
            </tr>
          </thead>
          {recipes.map((recipe) => (
            <tbody key={recipe.version}>
              <tr>
                <td className="nowrap">
                  Recipe {recipe.version}
                  {recipe.version === current && (
                    <StatusBadge tone="cerulean" label="Current" />
                  )}
                </td>
                <td className="nowrap">
                  {recipe.version === 1 ? (
                    "The first recipe"
                  ) : recipe.recipe === null ? (
                    "No longer kept"
                  ) : (
                    <LineCounts lines={recipe.diff} />
                  )}
                </td>
                <td>{recipe.reason ?? "The lab's recipe"}</td>
                <td className="nowrap">{proposedBy(recipe)}</td>
                <td>
                  {recipe.approved_by_name && recipe.approved_at ? (
                    <>
                      {recipe.approved_by_name},{" "}
                      <span className="nowrap">{when(recipe.approved_at)}</span>
                    </>
                  ) : (
                    "Nobody needed to"
                  )}
                </td>
              </tr>
              <tr>
                <td colSpan={5} className="round-details">
                  <details>
                    <summary>
                      {recipe.diff.length > 0
                        ? `What recipe ${String(recipe.version)} changed`
                        : `Recipe ${String(recipe.version)}`}
                    </summary>
                    {recipe.diff.length > 0 ? (
                      <DiffView
                        lines={recipe.diff}
                        label={`Recipe ${String(recipe.version)}'s changes`}
                      />
                    ) : (
                      <div className="document instructions">
                        {recipe.recipe ??
                          "Amazon Bedrock no longer has this recipe."}
                      </div>
                    )}
                  </details>
                </td>
              </tr>
            </tbody>
          ))}
        </table>
      </div>
    </section>
  );
}
