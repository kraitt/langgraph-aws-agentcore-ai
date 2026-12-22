import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EvaluationPage } from "./EvaluationPage";
import {
  scoredClaim,
  scoredEvaluation,
  stubFetch,
  stubFetchDown,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const claims = [
  scoredClaim(),
  scoredClaim({
    claim_id: "CLM-1106-E1",
    copy_of: "CLM-1106",
    payout: 220,
    right: false,
    mistake_cost: 30,
    cost: 0.0123,
    seconds: 41.5,
  }),
  scoredClaim({
    claim_id: "CLM-1114-E1",
    copy_of: "CLM-1114",
    status: "awaiting_sign_off",
    handler_decision: "decline",
    handler_payout: 0,
    payout: 1500,
    reason: "The trip was canceled for a covered reason.",
    right: false,
    mistake_cost: 1500,
  }),
  scoredClaim({
    claim_id: "CLM-1110-E1",
    grade: null,
    copy_of: "CLM-1110",
    status: "in_progress",
    handler_decision: "refer",
    handler_payout: 0,
    decision: null,
    payout: null,
    reason: null,
    mistake_cost: 0,
  }),
];

function rows() {
  const table = within(
    screen.getByRole("table", { name: "The evaluation's claims" }),
  );
  return table.getAllByRole("row").slice(1);
}

const cells = (row: HTMLElement) =>
  within(row)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);

it("shows the measures and each claim beside the handler's decision", async () => {
  stubFetch({ "/api/evaluations/eval-1": scoredEvaluation({ claims }) });
  render(<EvaluationPage runId="eval-1" />);
  expect(
    await screen.findByRole("heading", { name: "Evaluation 1" }),
  ).toBeDefined();
  expect(screen.getByText("Finished").className).toBe("pill run-finished");
  expect(
    screen.getByText(
      "Held-out set, 5 tiny claims, with 5 claim agents at once, on version 1: anthropic.claude-opus-4-6-v1 at low effort. Started Dec 6, 2026, 9:00 AM UTC. The judge is global.amazon.nova-2-lite-v1:0 at its default effort.",
    ),
  ).toBeDefined();

  const measures = within(screen.getByRole("list", { name: "Measures" }));
  expect(
    measures.getAllByRole("listitem").map((item) => item.textContent),
  ).toEqual([
    "80%Decision accuracy",
    "60%Accuracy",
    "2.31 of 3Average grade",
    "$1,530.00Cost of mistakes",
    "80%Straight through",
    "$0.0500Total processing cost",
    "$0.0100Model cost per claim",
    "$0.0004The judge's cost",
    "30.0 sTime per claim",
    "1 min 5 sTime for the whole run",
  ]);

  expect(rows().map(cells)).toEqual([
    [
      "CLM-1104-E1",
      "Decided",
      "Approved $250.00",
      "Approved $250.00",
      "Right",
      "B 2.12",
      "Yes",
      "No",
      "$0.00",
      "30.0 s",
      "$0.0100",
      "The delay is covered.",
    ],
    [
      "CLM-1106-E1",
      "Decided",
      "Approved $220.00",
      "Approved $250.00",
      "Miss",
      "B 2.12",
      "Yes",
      "No",
      "$30.00",
      "41.5 s",
      "$0.0123",
      "The delay is covered.",
    ],
    [
      "CLM-1114-E1",
      "Waiting for sign-off",
      "Approved $1,500.00",
      "Declined",
      "Miss",
      "B 2.12",
      "Yes",
      "No",
      "$1,500.00",
      "30.0 s",
      "$0.0100",
      "The trip was canceled for a covered reason.",
    ],
    [
      "CLM-1110-E1",
      "Not completed",
      "Not decided",
      "Referred",
      "N/A",
      "Not graded",
      "",
      "",
      "$0.00",
      "30.0 s",
      "$0.0100",
      "",
    ],
  ]);
  expect(
    rows().map((row) => within(row).getByText(/^(Right|Miss|N\/A)$/).className),
  ).toEqual(["pill right", "pill miss", "pill miss", "pill"]);
  expect(screen.queryByText(/couldn't complete/)).toBeNull();
  expect(
    screen.getByRole("link", { name: "CLM-1114-E1" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1114-E1");
});

it("gives a claim no result until it's worked, while the evaluation runs", async () => {
  const working = [
    scoredClaim({ status: "waiting", right: false }),
    scoredClaim({ status: "in_progress", right: false }),
    scoredClaim({ status: "in_progress", right: true }),
    scoredClaim({ status: "left_for_handler", right: false }),
    scoredClaim({ status: "decided", right: true }),
  ].map((claim, i) => ({ ...claim, claim_id: `CLM-${String(i)}-E1` }));
  const results = () =>
    rows().map((row) => {
      const pill = within(row).getByText(/^(Right|Miss|N\/A)$/);
      return [pill.textContent, pill.className, row.className];
    });

  stubFetch({
    "/api/evaluations/eval-1": scoredEvaluation({
      status: "running",
      claims: working,
    }),
  });
  render(<EvaluationPage runId="eval-1" />);
  await screen.findByRole("heading", { name: "Evaluation 1" });
  expect(results()).toEqual([
    ["N/A", "pill", ""],
    ["N/A", "pill", ""],
    ["N/A", "pill", ""],
    ["Miss", "pill miss", "miss"],
    ["Right", "pill right", ""],
  ]);

  cleanup();
  stubFetch({
    "/api/evaluations/eval-1": scoredEvaluation({
      status: "stopped",
      claims: working,
    }),
  });
  render(<EvaluationPage runId="eval-1" />);
  await screen.findByRole("heading", { name: "Evaluation 1" });
  expect(results().map(([result]) => result)).toEqual([
    "Miss",
    "Miss",
    "Right",
    "Miss",
    "Right",
  ]);
});

it.each([
  [1, "1 of its 5 claims", "It isn't scored"],
  [2, "2 of its 5 claims", "They aren't scored"],
])(
  "says when a finished evaluation has %i not completed",
  async (count, which, scored) => {
    stubFetch({
      "/api/evaluations/eval-1": scoredEvaluation({ not_completed: count }),
    });
    render(<EvaluationPage runId="eval-1" />);
    expect(
      await screen.findByText(
        `The agent couldn't complete ${which}, because its model kept reaching a rate limit or timing out. ${scored}. To score all 5, run the evaluation again with fewer claim agents at once.`,
      ),
    ).toBeDefined();
  },
);

it("says why an evaluation was stopped, and has no run time yet", async () => {
  stubFetch({
    "/api/evaluations/eval-1": scoredEvaluation({
      status: "stopped",
      stopped_because: "The agent stopped answering",
      eval_set: "evaluation",
      tiny: false,
      concurrency: 1,
      reasoning_effort: "none",
      finished_at: null,
      claim_count: 25,
      measures: { ...scoredEvaluation().measures, run_seconds: null },
    }),
  });
  render(<EvaluationPage runId="eval-1" />);
  expect(
    await screen.findByText(
      "This evaluation was stopped before it finished. The agent stopped answering. It is scored on what the agent decided, and a claim it didn't decide counts as a referral.",
    ),
  ).toBeDefined();
  expect(
    screen.getByText(/^Evaluation set, 25 claims, with 1 claim agent at once/),
  ).toBeDefined();
  expect(screen.getByText(/at no reasoning effort\./)).toBeDefined();
  expect(screen.getByText("Not finished")).toBeDefined();
});

it("says when the evaluation can't be loaded", async () => {
  stubFetchDown();
  render(<EvaluationPage runId="eval-9" />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Evaluation eval-9 can't be loaded",
  );
});
