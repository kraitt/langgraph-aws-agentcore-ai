import type {
  Confirmation,
  Conversation,
  CopilotStep,
  Turn,
} from "./conversation";

/** The Copilot's records for the tests, each with fields to change. */

export function copilotStep(fields: Partial<CopilotStep> = {}): CopilotStep {
  return {
    step_id: 1,
    turn_id: "turn-1",
    kind: "claims",
    name: "get_claim",
    main_input: "CLM-1003",
    inputs: { claim_id: "CLM-1003" },
    state: "done",
    output: '{"claim_id": "CLM-1003", "status": "awaiting_sign_off"}',
    sources: [],
    reason: null,
    started_at: "2026-12-12T10:00:00+00:00",
    seconds: 1.2,
    ...fields,
  };
}

export const confirmation: Confirmation = {
  claim_id: "CLM-1003",
  customer_name: "Daniel Okafor",
  amount: 3750,
  reason: "The surgery abroad is covered under section 7.",
};

export function turn(fields: Partial<Turn> = {}): Turn {
  return {
    turn_id: "turn-1",
    number: 1,
    message: "What is CLM-1003?",
    status: "done",
    card: null,
    answer_given: null,
    answer: "CLM-1003 waits for your sign-off.",
    model_calls: 2,
    cost: 0.0012,
    seconds: 4.5,
    error: null,
    started_at: "2026-12-12T10:00:00+00:00",
    paused_at: null,
    answered_at: null,
    ended_at: "2026-12-12T10:00:05+00:00",
    steps: [copilotStep()],
    ...fields,
  };
}

export function conversation(fields: Partial<Conversation> = {}): Conversation {
  return {
    conversation_id: "conv-1",
    title: "What is CLM-1003?",
    created_at: "2026-12-12T10:00:00+00:00",
    updated_at: "2026-12-12T10:00:05+00:00",
    handler_id: "HND-01",
    turns: [turn()],
    ...fields,
  };
}

export const started = { conversation_id: "conv-1", turn_id: "turn-2" };
