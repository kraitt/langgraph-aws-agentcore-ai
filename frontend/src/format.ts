import type {
  AllowedModel,
  Change,
  Decision,
  DocumentName,
  EvalSet,
  Evaluation,
  ReasoningEffort,
  RunStatus,
  Status,
} from "./api";

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const cents = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
});

const percentage = new Intl.NumberFormat("en-US", {
  style: "percent",
  maximumFractionDigits: 1,
});

const day = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

const clock = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
  timeZoneName: "short",
});

export const STATUSES: Status[] = [
  "waiting",
  "in_progress",
  "awaiting_sign_off",
  "sent_back",
  "decided",
  "left_for_handler",
];

export const statusLabels: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  awaiting_sign_off: "Waiting for sign-off",
  sent_back: "Sent back",
  decided: "Decided",
  left_for_handler: "Left for a handler",
};

export const runStatusLabels: Record<RunStatus, string> = {
  running: "Working",
  finished: "Finished",
  stopped: "Stopped",
};

export const decisionLabels: Record<Decision, string> = {
  approve: "Approved",
  decline: "Declined",
  refer: "Referred",
};

/** A claim's decision in words: an approval held for a sign-off is Approval
 * pending until a handler signs it off. */
export const decisionLabel = (status: Status, decision: Decision) =>
  status === "awaiting_sign_off"
    ? "Approval pending"
    : decisionLabels[decision];

export const effortLabels: Record<ReasoningEffort, string> = {
  none: "no reasoning effort",
  minimal: "minimal effort",
  low: "low effort",
  medium: "medium effort",
  default: "its default effort",
};

/** A model by its name where it's allowed, or else its id, and its effort. */
export function modelName(
  models: AllowedModel[],
  model: string,
  effort: ReasoningEffort,
) {
  const name = models.find((found) => found.model === model)?.name ?? model;
  return `${name}, ${effortLabels[effort]}`;
}

export const evalSetLabels: Record<EvalSet, string> = {
  evaluation: "Evaluation set",
  held_out: "Held-out set",
};

export const documentLabels: Record<DocumentName, string> = {
  policy_wording: "Policy wording",
  claims_manual: "Claims manual",
};

/** Format dollars, such as $1,250.00. */
export const money = (amount: number) => dollars.format(amount);

/** Format a model cost to a hundredth of a cent, such as $0.0123. */
export const cost = (amount: number) => cents.format(amount);

/** Format a share, such as 0.8 as 80%. */
export const percent = (share: number) => percentage.format(share);

/** N claim agents at once, such as 1 claim agent or 3 claim agents. */
export const agents = (count: number) =>
  `${String(count)} claim ${count === 1 ? "agent" : "agents"}`;

/** An evaluation's set and claims, such as Held-out set, 5 tiny claims. */
export const evaluationSet = (
  evaluation: Pick<Evaluation, "eval_set" | "tiny" | "claim_count">,
) =>
  `${evalSetLabels[evaluation.eval_set]}, ${String(evaluation.claim_count)} ${evaluation.tiny ? "tiny claims" : "claims"}`;

/** Format seconds, such as 42.5 s, or 3 min 5 s from a minute on. */
export function duration(seconds: number) {
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const whole = Math.round(seconds);
  return `${String(Math.floor(whole / 60))} min ${String(whole % 60)} s`;
}

/** Seconds from one time to another, such as a run's start and finish. */
export const between = (start: string, end: string) =>
  (new Date(end).getTime() - new Date(start).getTime()) / 1000;

/** Format a date such as 2026-06-24 as Jun 24, 2026. */
export const date = (isoDate: string) => day.format(new Date(isoDate));

/** Format a time such as 2026-12-02T11:37:09+00:00 as 11:37 AM UTC. */
export const time = (isoTime: string) => clock.format(new Date(isoTime));

/** An average grade such as 2.31 of 3, or Not graded. */
export const gradeOf = (score: number | null) =>
  score === null ? "Not graded" : `${score.toFixed(2)} of 3`;

/** One of the judge's checks, 1 or 0, as Yes or No. */
export const yesOrNo = (chance: number) => (chance >= 0.5 ? "Yes" : "No");

/** A time such as Dec 5, 2026 at 11:37 AM UTC. */
export const when = (iso: string) => `${date(iso)} at ${time(iso)}`;

/** Who changed a setting and when. */
export const changedBy = (change: Change) =>
  change.changed_by_name
    ? `Changed by ${change.changed_by_name} on ${when(change.changed_at)}`
    : `From the seed data, ${when(change.changed_at)}`;

/** Turn an identifier such as trip_delay into Trip delay. */
export function words(identifier: string) {
  const text = identifier.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Names as a list in words, such as "Dana Whitfield and Priya Raman". */
export function inWords(names: string[]) {
  const others = names.slice(0, -1);
  const last = names.at(-1) ?? "";
  return others.length ? `${others.join(", ")} and ${last}` : last;
}

/** What went wrong, from whatever was thrown. */
export const message = (failure: unknown) =>
  failure instanceof Error ? failure.message : String(failure);

/** A reason as a sentence, which some already are. */
export const sentence = (reason: string) =>
  reason.endsWith(".") ? reason : `${reason}.`;

/** That an evaluation finished without completing some of its claims, and what to do. */
export function notCompleted({
  not_completed: left,
  claim_count: count,
}: Pick<Evaluation, "not_completed" | "claim_count">) {
  const which = `${String(left)} of its ${String(count)} claims`;
  const scored = left === 1 ? "It isn't scored." : "They aren't scored.";
  return `The agent couldn't complete ${which}, because its model kept reaching a rate limit or timing out. ${scored} To score all ${String(count)}, run the evaluation again with fewer claim agents at once.`;
}

/** That a run was stopped, and why. */
export function runStopped(what: string, because: string | null) {
  const stopped = `This ${what} was stopped before it finished.`;
  return because ? `${stopped} ${sentence(because)}` : stopped;
}
