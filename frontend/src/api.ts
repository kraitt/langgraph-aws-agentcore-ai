import { accessToken, freshToken } from "./auth";
import type {
  Answer,
  Conversation,
  ConversationSummary,
  StartedTurn,
} from "./conversation";
import type { DataPage, DataTable } from "./records";

export type Status =
  | "waiting"
  | "in_progress"
  | "awaiting_sign_off"
  | "sent_back"
  | "decided"
  | "left_for_handler";
export type Decision = "approve" | "decline" | "refer";
export type RunStatus = "running" | "finished" | "stopped";
export type ReasoningEffort = "none" | "minimal" | "low" | "medium" | "default";
export type VersionStatus = "kept" | "trying" | "rolled_back";
export type EvalSet = "evaluation" | "held_out";
export type DocumentName = "policy_wording" | "claims_manual";

export interface ClaimSummary {
  claim_id: string;
  customer_name: string;
  claim_type: string;
  submitted_on: string;
  amount_claimed: number;
  status: Status;
  decision: Decision | null;
  payout: number | null;
  paid_amount: number | null;
  failures: number;
}

export interface Item {
  description: string;
  category: string;
  amount: number;
}

export interface ClaimDocument {
  name: string;
  type: string;
  content: string;
}

/** How an approval's payout was worked out. */
export interface Calculation {
  lines: { step: string; amount: number }[];
  payout: number;
}

/** A decision a handler sent back to the agent, with the note saying why. */
export interface SentBack {
  decision: Decision;
  payout: number;
  reason: string;
  section: string;
  calculation: Calculation | null;
  decided_by: string;
  decided_at: string;
  note: string;
  sent_back_by: string;
  sent_back_by_name: string;
  sent_back_at: string;
}

export interface Claim extends ClaimSummary {
  policy_id: string;
  customer_id: string;
  incident_date: string;
  incident_location: string;
  summary: string;
  story: string;
  items: Item[];
  documents: ClaimDocument[];
  thread_id: string | null;
  reason: string | null;
  section: string | null;
  calculation: Calculation | null;
  decided_by: string | null;
  manual_version: string | null;
  approval_limit: number | null;
  payment_refused: string | null;
  decided_at: string | null;
  signed_off_by: string | null;
  signed_off_by_name: string | null;
  signed_off_at: string | null;
  paid_amount: number | null;
  paid_at: string | null;
  sent_back: SentBack[];
  copy_of: string | null;
  evaluation_id: string | null;
}

export interface Policy {
  policy_id: string;
  customer_id: string;
  plan: string;
  plan_name: string;
  add_ons: string[];
  purchased_on: string;
  sold_through: string;
  trip: {
    destination: string;
    departs_on: string;
    returns_on: string;
    trip_cost: number;
  };
  travelers: string[];
  status: string;
}

export interface PreviousClaim {
  claim_id: string;
  filed_on: string;
  incident_date: string;
  claim_type: string;
  summary: string;
  outcome: string;
  amount_paid: number;
}

export interface Customer {
  customer_id: string;
  name: string;
  customer_since: string;
  previous_claims: PreviousClaim[];
}

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  can_approve_over_limit: boolean;
}

export interface Step {
  step_id: number;
  claim_id: string;
  thread_id: string;
  kind:
    | "tool_call"
    | "tool_result"
    | "lookup"
    | "memory_search"
    | "memory_save"
    | "message"
    | "refusal"
    | "send_back"
    | "error";
  name: string;
  content: string;
  created_at: string;
}

export interface RunClaim {
  claim_id: string;
  status: Status;
  decision: Decision | null;
  payout: number | null;
  paid_amount: number | null;
  cost: number;
  seconds: number;
  started_at: string | null;
}

export interface RunSummary {
  approved: number;
  declined: number;
  referred: number;
  awaiting_sign_off: { claim_id: string; payout: number }[];
  left_for_handler: string[];
  in_progress: string[];
}

export interface Run {
  number: number;
  run_id: string;
  kind: "dispatch" | "evaluation";
  status: RunStatus;
  concurrency: number;
  version: number;
  model: string;
  reasoning_effort: ReasoningEffort;
  started_at: string;
  finished_at: string | null;
  claims: RunClaim[];
  cost: number;
  seconds: number;
  summary: RunSummary | null;
  stopped_because: string | null;
  /** Cancelled by a handler, while the agents finish the step they're on. */
  cancelling: boolean;
}

export interface Measures {
  decision_accuracy: number;
  accuracy: number;
  cost_of_mistakes: number;
  straight_through: number;
  cost_per_claim: number;
  seconds_per_claim: number;
  run_seconds: number | null;
  grade: number | null;
}

/** The judge's grade of the agent's reason, from 0 for an F to 3 for an A, with its
 * two checks as 1 for yes or 0 for no. */
export interface Grade {
  score: number;
  letter: "F" | "C" | "B" | "A";
  same_grounds: number;
  same_section: number;
  cost: number;
}

export interface Evaluation {
  number: number;
  run_id: string;
  status: RunStatus;
  eval_set: EvalSet;
  tiny: boolean;
  concurrency: number;
  version: number;
  round_id: string | null;
  model: string;
  reasoning_effort: ReasoningEffort;
  started_at: string;
  finished_at: string | null;
  claim_count: number;
  /** The claims it finished without deciding, which aren't scored. */
  not_completed: number;
  cost: number;
  /** What grades it, which it keeps from its start. */
  judge: ModelChoice;
  judge_cost: number;
  seconds: number;
  measures: Measures;
  stopped_because: string | null;
}

/** One of an evaluation's copies beside the handler's decision on its claim. */
export interface ScoredClaim {
  claim_id: string;
  copy_of: string;
  status: Status;
  handler_decision: Decision;
  handler_payout: number;
  decision: Decision | null;
  payout: number | null;
  reason: string | null;
  right: boolean;
  mistake_cost: number;
  cost: number;
  seconds: number;
  grade: Grade | null;
}

export interface ScoredEvaluation extends Evaluation {
  claims: ScoredClaim[];
}

export interface SectionHeading {
  number: number;
  title: string;
  topics: string[];
}

export interface Section extends SectionHeading {
  document: DocumentName;
  text: string;
}

export interface Objectives {
  accuracy: number;
  grade: number;
}

/** Accuracy and the grade as a difference; cost and time as a share of before. */
export interface Margins {
  accuracy: number;
  grade: number;
  cost_per_claim: number;
  seconds_per_claim: number;
}

export interface SettingValues {
  approval_limit: number;
  objectives: Objectives;
  noise: Margins;
  tolerance: Margins;
  round_spending_limit: number;
  round_concurrency: number;
}

export type SettingName = keyof SettingValues;

export interface Change {
  changed_by: string | null;
  changed_by_name: string | null;
  changed_at: string;
}

/** The judge is chosen on its own, and has no change until a handler chooses one. */
export interface Settings extends SettingValues {
  judge: ModelChoice;
  changes: Record<SettingName, Change> & { judge?: Change };
}

/** A model the claim agent or the judge may use, priced in dollars per million tokens. */
export interface AllowedModel {
  model: string;
  name: string;
  reasoning_efforts: ReasoningEffort[];
  input_price: number;
  output_price: number;
}

export interface Configuration {
  version: number;
  instructions: string;
  model: string;
  reasoning_effort: ReasoningEffort;
}

/** A model, at one of its reasoning efforts. */
export type ModelChoice = Pick<Configuration, "model" | "reasoning_effort">;

export interface DiffLine {
  kind: "hunk" | "context" | "added" | "removed";
  text: string;
}

export interface Version extends Omit<Configuration, "instructions"> {
  /** Null once Amazon Bedrock no longer has this version's text. */
  instructions: string | null;
  status: VersionStatus;
  current: boolean;
  /** The averages of the held-out evaluations rounds ran on it, if any. */
  held_out: Scores | null;
  proposed_from: number | null;
  reason: string | null;
  round_id: string | null;
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  created_at: string;
  diff: DiffLine[];
}

export type RoundStatus = "working" | "waiting" | "finished" | "stopped";
export type ProposalTool = "propose_change" | "propose_recipe";

/** A version's averages over a round's evaluations on one set. */
export interface Scores {
  runs: number;
  accuracy: number;
  grade: number | null;
  cost_per_claim: number;
  seconds_per_claim: number;
}

/** What the improver proposes, without its text, which only the proposal's diff shows:
 * a change's model, effort and reason, or a recipe's reason. */
export interface ProposalArgs {
  model?: string;
  reasoning_effort?: ReasoningEffort;
  reason?: string;
}

export interface Proposal {
  tool: ProposalTool;
  args: ProposalArgs;
}

export interface RoundDecision extends Proposal {
  decision: "approve" | "reject";
  reason: string | null;
  handler_id: string;
  handler_name: string | null;
  decided_at: string;
}

export interface Round {
  number: number;
  round_id: string;
  status: RoundStatus;
  stage: string;
  recipe_version: number;
  settings: SettingValues;
  models: AllowedModel[];
  version_before: number;
  version_tried: number | null;
  reason: string | null;
  scores_before: Scores | null;
  scores_after: Scores | null;
  verdict: "kept" | "rolled_back" | null;
  why: string | null;
  proposal: Proposal | null;
  proposal_diff: DiffLine[];
  /** Whether someone has changed the proposal's text in Amazon Bedrock. */
  draft_changed: boolean;
  decisions: RoundDecision[];
  started_by: string | null;
  started_by_name: string | null;
  started_at: string;
  stopped_by: string | null;
  stopped_because: string | null;
  finished_at: string | null;
  cost: number;
  left: number;
}

export interface Recipe {
  version: number;
  /** Null once Amazon Bedrock no longer has this recipe. */
  recipe: string | null;
  reason: string | null;
  round_id: string | null;
  approved_by: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  created_at: string;
  diff: DiffLine[];
}

interface Invalid {
  loc: (string | number)[];
  msg: string;
}

/** The backend's reason for refusing a request: its own words, or each value
 * FastAPI found out of range with where it is. */
function problem(detail: unknown) {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail) || detail.length === 0) return undefined;
  return (detail as Invalid[])
    .map(({ loc, msg }) => `${loc.slice(1).join(" ")}: ${msg}`)
    .join("; ");
}

/** Where the backend is: the address built in for a dashboard deployed apart from it,
 * or else the dashboard's own. */
const backend = () =>
  (import.meta.env.VITE_UNDERCOVER_API as string | undefined) ?? "";

/** Call the backend with the signed-in handler's token, and return its reply. */
async function call<T>(
  path: string,
  init: RequestInit = {},
  signIn = accessToken,
): Promise<T> {
  const token = await signIn();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(backend() + path, { ...init, headers });
  if (!response.ok) {
    const { detail } = (await response.json()) as { detail?: unknown };
    throw new Error(
      problem(detail) ?? `${path} replied ${String(response.status)}`,
    );
  }
  return (await response.json()) as T;
}

const claimPath = (claimId: string) =>
  `/api/claims/${encodeURIComponent(claimId)}`;

export const getMe = () => call<Handler>("/api/me");
export const listClaims = () => call<ClaimSummary[]>("/api/claims");
export const getClaim = (claimId: string) => call<Claim>(claimPath(claimId));
export const listSteps = (claimId: string) =>
  call<Step[]>(`${claimPath(claimId)}/steps`);
export const getPolicy = (policyId: string) =>
  call<Policy>(`/api/policies/${encodeURIComponent(policyId)}`);
export const getCustomer = (customerId: string) =>
  call<Customer>(`/api/customers/${encodeURIComponent(customerId)}`);
export const listHandlers = () => call<Handler[]>("/api/handlers");
export const getSettings = () => call<Settings>("/api/settings");
export const listModels = () => call<AllowedModel[]>("/api/models");
export const getCurrentVersion = () =>
  call<Configuration>("/api/configuration/current");
export const listVersions = () =>
  call<Version[]>("/api/configuration/versions");
export const listSections = (document: DocumentName) =>
  call<SectionHeading[]>(`/api/documents/${document}/sections`);
export const getLatestDispatch = () =>
  call<Run | null>("/api/dispatches/latest");

export const listEvaluations = () => call<Evaluation[]>("/api/evaluations");
export const listRounds = () => call<Round[]>("/api/rounds");
export const listRecipes = () => call<Recipe[]>("/api/recipes");
export const listDataTables = () => call<DataTable[]>("/api/data");
export const readDataTable = (table: string, after: string) =>
  call<DataPage>(
    `/api/data/${encodeURIComponent(table)}?after=${encodeURIComponent(after)}`,
  );
export const getEvaluation = (runId: string) =>
  call<ScoredEvaluation>(`/api/evaluations/${encodeURIComponent(runId)}`);

const send = <T>(
  method: string,
  path: string,
  body?: object,
  signIn = accessToken,
) =>
  call<T>(
    path,
    {
      method,
      headers: { "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    },
    signIn,
  );

const post = <T>(path: string, body?: object) => send<T>("POST", path, body);

interface StartedRun {
  run_id: string;
}

interface StartedRound {
  round_id: string;
}

export const startDispatch = (concurrency: number) =>
  post<StartedRun>("/api/dispatches", { concurrency });

export const cancelDispatch = (runId: string) =>
  post<Run>(`/api/dispatches/${encodeURIComponent(runId)}/cancel`);

interface Reset {
  claims: number;
}

export const resetClaims = () => post<Reset>("/api/reset");

interface EvaluationsReset {
  deleted: number;
}

export const resetEvaluations = () =>
  post<EvaluationsReset>("/api/evaluations/reset");

export const resetImprovement = () =>
  post<Configuration>("/api/improvement/reset");

export const startEvaluation = (
  evalSet: EvalSet,
  tiny: boolean,
  concurrency: number,
) =>
  post<StartedRun>("/api/evaluations", {
    eval_set: evalSet,
    tiny,
    concurrency,
  });

export const stopEvaluation = (runId: string) =>
  post<Evaluation>(`/api/evaluations/${encodeURIComponent(runId)}/stop`);

export const signOff = (claimId: string) =>
  post<Claim>(`${claimPath(claimId)}/sign-off`);

export const sendBack = (claimId: string, note: string) =>
  post<Claim>(`${claimPath(claimId)}/send-back`, { note });

export const changeSettings = (values: SettingValues) =>
  send<Settings>("PUT", "/api/settings", values);

export const chooseJudge = (choice: ModelChoice) =>
  send<Settings>("PUT", "/api/settings/judge", choice);

export const chooseModel = (choice: ModelChoice) =>
  send<Configuration>("PUT", "/api/configuration/model", choice);

const roundPath = (roundId: string) =>
  `/api/rounds/${encodeURIComponent(roundId)}`;

export const startRound = () => post<StartedRound>("/api/rounds");

export const stopRound = (roundId: string) =>
  post<Round>(`${roundPath(roundId)}/stop`);

export const approveProposal = (roundId: string) =>
  post<Round>(`${roundPath(roundId)}/approval`);

export const rejectProposal = (roundId: string, reason: string) =>
  post<Round>(`${roundPath(roundId)}/rejection`, { reason });

// The Copilot works with the handler's sign-in, so each send to it hands on one that
// lasts the turn.
const handOn = <T>(path: string, body: object) =>
  send<T>("POST", path, body, freshToken);

const conversationPath = (conversationId: string) =>
  `/api/conversations/${encodeURIComponent(conversationId)}`;

export const listConversations = () =>
  call<ConversationSummary[]>("/api/conversations");

export const getConversation = (conversationId: string) =>
  call<Conversation>(conversationPath(conversationId));

export const startConversation = (message: string) =>
  handOn<StartedTurn>("/api/conversations", { message });

export const sendMessage = (conversationId: string, message: string) =>
  handOn<StartedTurn>(`${conversationPath(conversationId)}/messages`, {
    message,
  });

export const answerConfirmation = (conversationId: string, answer: Answer) =>
  handOn<StartedTurn>(`${conversationPath(conversationId)}/confirmation`, {
    answer,
  });
