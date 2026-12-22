import type { Source } from "./lookups";

/** A conversation with the Copilot, as the backend keeps it: `api.ts` fetches it. */

export type CardKind =
  "claims" | "customers" | "context" | "work" | "memory" | "action";

/** A step still working when its turn no longer is shows as stopped. */
export type CardState = "working" | "done" | "refused" | "failed" | "stopped";

/** A turn working 20 minutes after it started or was answered shows as stopped. */
export type TurnStatus = "working" | "waiting" | "done" | "failed" | "stopped";

export type Answer = "sign_off" | "cancel";

/** What the confirmation card shows, which the backend reads from the claim. */
export interface Confirmation {
  claim_id: string;
  customer_name: string;
  amount: number;
  reason: string;
}

/** A tool the Copilot called, as a card in the sidebar. */
export interface CopilotStep {
  step_id: number;
  turn_id: string;
  kind: CardKind;
  name: string;
  main_input: string;
  inputs: Record<string, unknown>;
  state: CardState;
  output: string | null;
  sources: Source[];
  reason: string | null;
  started_at: string;
  seconds: number | null;
}

export interface Turn {
  turn_id: string;
  number: number;
  message: string;
  status: TurnStatus;
  card: Confirmation | null;
  answer_given: Answer | null;
  answer: string | null;
  model_calls: number | null;
  cost: number | null;
  seconds: number;
  error: string | null;
  started_at: string;
  paused_at: string | null;
  answered_at: string | null;
  ended_at: string | null;
  steps: CopilotStep[];
}

export interface ConversationSummary {
  conversation_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation extends ConversationSummary {
  handler_id: string;
  turns: Turn[];
}

export interface StartedTurn {
  conversation_id: string;
  turn_id: string;
}

/** Where the conversation stands: its latest turn's status, or none yet. */
export const standing = (conversation?: Conversation) =>
  conversation?.turns.at(-1)?.status;

/** Whether the Copilot is working on the conversation now. */
export const isWorking = (conversation?: Conversation) =>
  standing(conversation) === "working";

export const kindLabels: Record<CardKind, string> = {
  claims: "Claims",
  customers: "Customers and policies",
  context: "The context layer",
  work: "The agent's work",
  memory: "Memory",
  action: "An action",
};

// What the dashboard remembers in this browser: whether the sidebar is open, and the
// conversation each handler last had open.
export const OPEN_KEY = "copilot-open";
export const conversationKey = (handlerId: string) =>
  `copilot-conversation-${handlerId}`;

export const SUGGESTIONS = [
  "What needs me today?",
  "How did the latest dispatch go?",
  "Which payouts are waiting for a sign-off?",
  "What does our wording mean by unattended?",
];
