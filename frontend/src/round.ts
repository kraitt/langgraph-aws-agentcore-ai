import type { Handler, ProposalTool, Round, RoundStatus } from "./api";
import { sentence } from "./format";
import type { Tone } from "./ui";

/** The stages of a round in order, as the page names them in its progress. */
export const stageLabels = {
  first_evaluations: "First evaluations",
  improving: "The improver is working",
  change_waiting: "A change is waiting for approval",
  evaluating: "Evaluations",
  verdict: "Verdict",
  recipe_waiting: "A new recipe is waiting for approval",
} as const;

export type RoundStage = keyof typeof stageLabels;

export const roundStages = Object.keys(stageLabels) as RoundStage[];

export const isOpen = (round: Round) =>
  round.status === "working" || round.status === "waiting";

export const roundBadges: Record<RoundStatus, { tone: Tone; label: string }> = {
  working: { tone: "marigold", label: "Open" },
  waiting: { tone: "marigold", label: "Open" },
  finished: { tone: "green", label: "Finished" },
  stopped: { tone: "coral", label: "Stopped" },
};

export const verdictBadges = {
  kept: { tone: "green", label: "Kept" },
  rolled_back: { tone: "coral", label: "Rolled back" },
} as const;

export const kindOf = (tool: ProposalTool) =>
  tool === "propose_recipe" ? "recipe" : "change";

/** The stage an open round is at, or null once it has closed. The backend says
 * how far the evaluations have got, so those two stages come from its words. */
export function stageOf(round: Round): RoundStage | null {
  if (round.status === "waiting")
    return round.proposal?.tool === "propose_recipe"
      ? "recipe_waiting"
      : "change_waiting";
  if (round.status !== "working") return null;
  if (round.verdict) return "verdict";
  if (round.stage.startsWith("First evaluations")) return "first_evaluations";
  if (round.stage.startsWith("Evaluations")) return "evaluating";
  return "improving";
}

/** Where an open round has got to, such as "First evaluations, 2 of 3", or
 * "Kept: accuracy improved" once its verdict is in. */
export function whereRoundIs(round: Round): string {
  const stage = stageOf(round);
  if (stage === null) return "";
  if (stage === "verdict" && round.verdict)
    return `${verdictBadges[round.verdict].label}: ${round.why ?? ""}`;
  if (stage === "first_evaluations" || stage === "evaluating")
    return round.stage;
  return stageLabels[stage];
}

/** Who stopped a round, by name, or why it stopped. */
export function stoppedBecause(round: Round, handlers: Handler[]) {
  if (!round.stopped_by) return `Stopped: ${round.stopped_because ?? ""}`;
  const name = handlers.find(
    (handler) => handler.handler_id === round.stopped_by,
  )?.name;
  return `Stopped by ${name ?? round.stopped_by}`;
}

/** How a finished or stopped round ended. */
export function outcome(round: Round, handlers: Handler[]) {
  if (round.status === "stopped")
    return sentence(stoppedBecause(round, handlers));
  if (!round.verdict) return "Finished. The improver proposed no change.";
  const verdict = verdictBadges[round.verdict].label.toLowerCase();
  return `Finished. Version ${String(round.version_tried)} was ${verdict}: ${round.why ?? ""}.`;
}
