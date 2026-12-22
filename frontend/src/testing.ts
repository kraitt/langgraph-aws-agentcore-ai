import type { ReactElement } from "react";
import { createElement } from "react";
import { vi } from "vitest";
import type {
  AllowedModel,
  Claim,
  ClaimSummary,
  Customer,
  Evaluation,
  Handler,
  Policy,
  Recipe,
  Round,
  Run,
  RunClaim,
  Scores,
  ScoredClaim,
  ScoredEvaluation,
  SentBack,
  Settings,
  Step,
  Version,
} from "./api";
import type { DataPage, DataTable } from "./records";
import { Me } from "./me";

type Routes = Record<string, unknown>;

/** Stub fetch with a reply per path, or per "POST /path" for a post.
 * A reply is the JSON to send, or a function that makes the Response. */
export function stubFetch(routes: Routes) {
  const fetch = vi.fn((input: string, init?: RequestInit) => {
    const key = init?.method ? `${init.method} ${input}` : input;
    if (!(key in routes)) {
      return Promise.resolve(new Response("{}", { status: 404 }));
    }
    const reply = routes[key];
    return Promise.resolve(
      typeof reply === "function"
        ? (reply as () => Response)()
        : Response.json(reply),
    );
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

export function stubFetchDown() {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
}

export function claimSummary(fields: Partial<ClaimSummary> = {}): ClaimSummary {
  return {
    claim_id: "CLM-1001",
    customer_name: "Maya Patel",
    claim_type: "trip_delay",
    submitted_on: "2026-06-24",
    amount_claimed: 420,
    status: "waiting",
    decision: null,
    payout: null,
    paid_amount: null,
    failures: 0,
    ...fields,
  };
}

export function run(fields: Partial<Run> = {}): Run {
  return {
    number: 1,
    run_id: "run-1",
    kind: "dispatch",
    status: "running",
    concurrency: 3,
    version: 1,
    model: "anthropic.claude-opus-4-6-v1",
    reasoning_effort: "low",
    started_at: "2026-12-02T11:37:09+00:00",
    finished_at: null,
    claims: [],
    cost: 0,
    seconds: 0,
    summary: null,
    stopped_because: null,
    cancelling: false,
    ...fields,
  };
}

export function runClaim(fields: Partial<RunClaim> = {}): RunClaim {
  return {
    claim_id: "CLM-1001",
    status: "waiting",
    decision: null,
    payout: null,
    paid_amount: null,
    cost: 0,
    seconds: 0,
    started_at: null,
    ...fields,
  };
}

export function claim(fields: Partial<Claim> = {}): Claim {
  return {
    ...claimSummary(),
    policy_id: "POL-2001",
    customer_id: "CUS-3001",
    incident_date: "2026-06-18",
    incident_location: "Rome, Italy",
    summary: "Flight home canceled by the airline",
    story: "My flight home from Rome was canceled.",
    items: [
      { description: "Airport hotel", category: "accommodation", amount: 245 },
      { description: "Dinner and breakfast", category: "meals", amount: 95 },
      { description: "Taxis", category: "transport", amount: 80 },
    ],
    documents: [
      {
        name: "Hotel receipt",
        type: "receipt",
        content: "Hotel Aurelia. Total paid: $245.00.",
      },
    ],
    thread_id: null,
    reason: null,
    section: null,
    calculation: null,
    decided_by: null,
    manual_version: null,
    approval_limit: null,
    payment_refused: null,
    decided_at: null,
    signed_off_by: null,
    signed_off_by_name: null,
    signed_off_at: null,
    paid_amount: null,
    paid_at: null,
    sent_back: [],
    copy_of: null,
    evaluation_id: null,
    ...fields,
  };
}

export function sentBack(fields: Partial<SentBack> = {}): SentBack {
  return {
    decision: "approve",
    payout: 1500,
    reason: "The treatment is covered.",
    section: "Section 7, Emergency Medical",
    calculation: {
      lines: [{ step: "Hospital bill", amount: 1500 }],
      payout: 1500,
    },
    decided_by: "UnderCover Agent, version 1",
    decided_at: "2026-12-05T10:00:00+00:00",
    note: "Please check the deductible again.",
    sent_back_by: "HND-01",
    sent_back_by_name: "Dana Whitfield",
    sent_back_at: "2026-12-05T11:37:09+00:00",
    ...fields,
  };
}

export const policy: Policy = {
  policy_id: "POL-2001",
  customer_id: "CUS-3001",
  plan: "premium",
  plan_name: "UnderCover Premium",
  add_ons: ["electronics_plus"],
  purchased_on: "2026-04-22",
  sold_through: "Meridian Air checkout",
  trip: {
    destination: "Rome, Italy",
    departs_on: "2026-06-10",
    returns_on: "2026-06-18",
    trip_cost: 3100,
  },
  travelers: ["Maya Patel"],
  status: "active",
};

export const customer: Customer = {
  customer_id: "CUS-3001",
  name: "Maya Patel",
  customer_since: "2023-04-11",
  previous_claims: [
    {
      claim_id: "CLM-0412",
      filed_on: "2024-08-19",
      incident_date: "2024-08-09",
      claim_type: "baggage_delay",
      summary: "Checked bag arrived 30 hours late",
      outcome: "approved",
      amount_paid: 140,
    },
  ],
};

export const handlers: Handler[] = [
  {
    handler_id: "HND-01",
    name: "Dana Whitfield",
    role: "Senior Claims Handler",
    can_approve_over_limit: true,
  },
  {
    handler_id: "HND-02",
    name: "Marcus Oyelaran",
    role: "Claims Handler",
    can_approve_over_limit: false,
  },
];

export const [dana, marcus] = handlers;

/** The page as a signed-in handler sees it, Dana Whitfield unless another. */
export const signedIn = (page: ReactElement, me: Handler = dana) =>
  createElement(Me.Provider, { value: me }, page);

export function step(fields: Partial<Step> = {}): Step {
  return {
    step_id: 1,
    claim_id: "CLM-1001",
    thread_id: "thread-1",
    kind: "tool_call",
    name: "get_claim",
    content: '{"claim_id": "CLM-1001"}',
    created_at: "2026-12-01T10:00:00+00:00",
    ...fields,
  };
}

export function evaluation(fields: Partial<Evaluation> = {}): Evaluation {
  return {
    number: 1,
    run_id: "eval-1",
    status: "finished",
    eval_set: "held_out",
    tiny: true,
    concurrency: 5,
    version: 1,
    round_id: null,
    model: "anthropic.claude-opus-4-6-v1",
    reasoning_effort: "low",
    started_at: "2026-12-06T09:00:00+00:00",
    finished_at: "2026-12-06T09:01:05+00:00",
    claim_count: 5,
    not_completed: 0,
    cost: 0.05,
    judge: {
      model: "global.amazon.nova-2-lite-v1:0",
      reasoning_effort: "default",
    },
    judge_cost: 0.0004,
    seconds: 150,
    measures: {
      decision_accuracy: 0.8,
      accuracy: 0.6,
      cost_of_mistakes: 1530,
      straight_through: 0.8,
      cost_per_claim: 0.01,
      seconds_per_claim: 30,
      run_seconds: 65,
      grade: 2.31,
    },
    stopped_because: null,
    ...fields,
  };
}

export function scoredClaim(fields: Partial<ScoredClaim> = {}): ScoredClaim {
  return {
    claim_id: "CLM-1104-E1",
    copy_of: "CLM-1104",
    status: "decided",
    handler_decision: "approve",
    handler_payout: 250,
    decision: "approve",
    payout: 250,
    reason: "The delay is covered.",
    right: true,
    mistake_cost: 0,
    cost: 0.01,
    seconds: 30,
    grade: {
      score: 2.12,
      letter: "B",
      same_grounds: 0.92,
      same_section: 0.31,
      cost: 0.00008,
    },
    ...fields,
  };
}

export function scoredEvaluation(
  fields: Partial<ScoredEvaluation> = {},
): ScoredEvaluation {
  return { ...evaluation(), claims: [scoredClaim()], ...fields };
}

const SEEDED = "2026-12-01T09:00:00+00:00";

export function settings(fields: Partial<Settings> = {}): Settings {
  const seeded = {
    changed_by: null,
    changed_by_name: null,
    changed_at: SEEDED,
  };
  return {
    approval_limit: 1000,
    objectives: { accuracy: 0.6, grade: 1 },
    noise: {
      accuracy: 0.1,
      grade: 0.15,
      cost_per_claim: 0.15,
      seconds_per_claim: 0.15,
    },
    tolerance: {
      accuracy: 0.1,
      grade: 0.15,
      cost_per_claim: 1,
      seconds_per_claim: 0.25,
    },
    round_spending_limit: 0.5,
    round_concurrency: 25,
    judge: { model: "global.amazon.ergo-1.0", reasoning_effort: "default" },
    changes: {
      approval_limit: seeded,
      objectives: seeded,
      noise: seeded,
      tolerance: seeded,
      round_spending_limit: seeded,
      round_concurrency: seeded,
    },
    ...fields,
  };
}

export const models: AllowedModel[] = [
  {
    model: "anthropic.claude-opus-4-6-v1",
    name: "Claude Opus 4.6",
    reasoning_efforts: ["low", "medium"],
    input_price: 5.5,
    output_price: 27.5,
  },
  {
    model: "global.amazon.ergo-1.0",
    name: "Amazon Ergo 1.0",
    reasoning_efforts: ["default"],
    input_price: 1,
    output_price: 3,
  },
];

export function version(fields: Partial<Version> = {}): Version {
  return {
    version: 1,
    instructions: "# Working a claim\n\nRead the claim.",
    model: "anthropic.claude-opus-4-6-v1",
    reasoning_effort: "low",
    status: "kept",
    current: true,
    held_out: null,
    proposed_from: null,
    reason: null,
    round_id: null,
    approved_by: null,
    approved_by_name: null,
    approved_at: null,
    created_at: SEEDED,
    diff: [],
    ...fields,
  };
}

export function scores(fields: Partial<Scores> = {}): Scores {
  return {
    runs: 2,
    accuracy: 0.64,
    grade: 1.8,
    cost_per_claim: 0.0012,
    seconds_per_claim: 20,
    ...fields,
  };
}

export function round(fields: Partial<Round> = {}): Round {
  return {
    number: 1,
    round_id: "round-1",
    status: "working",
    stage: "First evaluations, 2 of 3",
    recipe_version: 1,
    settings: settings(),
    models,
    version_before: 1,
    version_tried: null,
    reason: null,
    scores_before: null,
    scores_after: null,
    verdict: null,
    why: null,
    proposal: null,
    proposal_diff: [],
    draft_changed: false,
    decisions: [],
    started_by: "HND-01",
    started_by_name: "Dana Whitfield",
    started_at: "2026-12-07T10:00:00+00:00",
    stopped_by: null,
    stopped_because: null,
    finished_at: null,
    cost: 0.1234,
    left: 0.3766,
    ...fields,
  };
}

export function recipe(fields: Partial<Recipe> = {}): Recipe {
  return {
    version: 1,
    recipe: "1. Call read_results.",
    reason: null,
    round_id: null,
    approved_by: null,
    approved_by_name: null,
    approved_at: null,
    created_at: SEEDED,
    diff: [],
    ...fields,
  };
}

export function dataTable(name: string, keys: string[]): DataTable {
  return { name, table_name: `undercover_${name}`, keys };
}

export function dataPage(fields: Partial<DataPage> = {}): DataPage {
  return {
    table: dataTable("handlers", ["handler_id"]),
    items: [],
    next: null,
    ...fields,
  };
}
