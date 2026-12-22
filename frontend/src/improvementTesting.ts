import { screen, within } from "@testing-library/react";
import type { Round } from "./api";
import {
  handlers,
  recipe,
  round,
  scores,
  settings,
  stubFetch,
  version,
} from "./testing";

/** The rounds, recipes and versions the Improvement page's tests share. */

export const DECIDED = "2026-12-07T10:30:00+00:00";

export const CHANGE = {
  tool: "propose_change" as const,
  args: {
    model: "global.amazon.ergo-1.0",
    reasoning_effort: "default" as const,
    reason: "Most mistakes missed the section.",
  },
};

export const WAITING = round({
  status: "waiting",
  stage: "A change waiting for approval",
  proposal: CHANGE,
  proposal_diff: [
    { kind: "hunk", text: "@@ -1,2 +1,3 @@" },
    { kind: "context", text: "# Working a claim" },
    { kind: "added", text: "Read the section first." },
  ],
});

export const VERSIONS = [
  version({ version: 1, held_out: scores() }),
  version({
    version: 2,
    status: "rolled_back",
    current: false,
    round_id: "round-1",
    held_out: scores({ accuracy: 0.55, grade: 1.2 }),
  }),
  version({
    version: 3,
    status: "kept",
    round_id: "round-2",
    held_out: scores({ accuracy: 0.76, grade: 2.31 }),
  }),
  version({ version: 4, status: "trying", round_id: "round-3" }),
];

export function routes(rounds: Round[], extra: Record<string, unknown> = {}) {
  return {
    "/api/rounds": rounds,
    "/api/recipes": [
      recipe({
        version: 2,
        recipe: "1. Call read_results.\n2. Fix the worst claim.",
        reason: "Shorter rounds.",
        round_id: "round-2",
        approved_by_name: "Dana Whitfield",
        approved_at: DECIDED,
        diff: [
          { kind: "hunk", text: "@@ -1 +1,2 @@" },
          { kind: "context", text: "1. Call read_results." },
          { kind: "added", text: "2. Fix the worst claim." },
        ],
      }),
      recipe(),
    ],
    "/api/configuration/versions": [version()],
    "/api/evaluations": [],
    "/api/handlers": handlers,
    "/api/settings": settings(),
    ...extra,
  };
}

export const refusal = (detail: string) => () =>
  Response.json({ detail }, { status: 409 });

export async function dialogOf(name: string) {
  return within(await screen.findByRole("dialog", { name }));
}

export async function regionOf(name: string) {
  return within(await screen.findByRole("region", { name }));
}

export const posts = (fetch: ReturnType<typeof stubFetch>) =>
  fetch.mock.calls.filter(([, init]) => init?.method === "POST");

export const KEPT = round({
  number: 2,
  round_id: "round-2",
  status: "finished",
  recipe_version: 2,
  version_tried: 3,
  reason: "Most mistakes missed the section.",
  scores_before: scores(),
  scores_after: scores({ accuracy: 0.76, grade: 2.31 }),
  verdict: "kept",
  why: "accuracy improved",
  decisions: [
    {
      ...CHANGE,
      decision: "reject",
      reason: "Keep the instructions short.",
      handler_id: "HND-01",
      handler_name: "Dana Whitfield",
      decided_at: DECIDED,
    },
    {
      ...CHANGE,
      decision: "approve",
      reason: null,
      handler_id: "HND-01",
      handler_name: "Dana Whitfield",
      decided_at: DECIDED,
    },
  ],
  cost: 0.4321,
});

export const ROLLED_BACK = round({
  status: "finished",
  version_tried: 2,
  scores_before: scores(),
  scores_after: scores({ accuracy: 0.55, grade: null }),
  verdict: "rolled_back",
  why: "it missed the objectives on accuracy",
});
