import type { Page } from "@playwright/test";
import { expect } from "@playwright/test";
import { recordDecision, test } from "./api";

interface ScoredClaim {
  claim_id: string;
  copy_of: string;
  handler_decision: "approve" | "decline" | "refer";
  handler_payout: number;
}

/** The queue's claims, and its counts by state added up. */
async function queue(page: Page) {
  await page.goto("/");
  const links = page
    .getByRole("table", { name: "The claims queue" })
    .getByRole("link");
  await expect(links).toHaveCount(26);
  const counts = await page
    .getByRole("list", { name: "Claims by state" })
    .locator(".count")
    .allTextContents();
  return {
    claims: await links.allTextContents(),
    total: counts.reduce((sum, count) => sum + Number(count), 0),
  };
}

/** Each copy with the agent's decision: the handler's, except on the first copy a
 * handler declined, where the agent approves $1,500.00, which waits for a sign-off
 * nobody gives a copy. With the straight-through rate those decisions make. */
function decide(claims: ScoredClaim[]) {
  const wrong = claims.find((claim) => claim.handler_decision === "decline");
  if (!wrong) throw new Error("The tiny five have no claim a handler declined");
  const decisions = claims.map((claim) => ({
    claim,
    decision:
      claim === wrong
        ? { decision: "approve", payout: 1500 }
        : { decision: claim.handler_decision, payout: claim.handler_payout },
  }));
  const referred = decisions.filter(
    ({ decision }) => decision.decision === "refer",
  ).length;
  const share = (claims.length - referred) / claims.length;
  return { wrong, decisions, straightThrough: `${String(share * 100)}%` };
}

test("an evaluation played out through the API shows on the scoreboard", async ({
  page,
  agent,
  dana,
  asked,
}) => {
  const before = await queue(page);
  expect(before.total).toBe(26);

  const started = await dana.post("/api/evaluations", {
    data: { eval_set: "held_out", tiny: true, concurrency: 5 },
  });
  const { run_id: runId } = (await started.json()) as { run_id: string };
  expect(asked).toEqual([{ operation: "work_run", run_id: runId }]);
  const evaluation = (await (
    await dana.get(`/api/evaluations/${runId}`)
  ).json()) as { number: number; claims: ScoredClaim[] };
  expect(evaluation.claims).toHaveLength(5);

  const { wrong, decisions, straightThrough } = decide(evaluation.claims);
  for (const { claim, decision } of decisions) {
    const path = `/api/claims/${claim.claim_id}`;
    const thread = { thread_id: `e2e-${claim.claim_id}` };
    await agent.post(`${path}/start`, { data: thread });
    await agent.post(`${path}/model-calls`, {
      data: {
        ...thread,
        run_id: runId,
        input_tokens: 1000,
        output_tokens: 100,
        cost: 0.01,
      },
    });
    await agent.post(`${path}/work-times`, {
      data: {
        ...thread,
        run_id: runId,
        started_at: new Date().toISOString(),
        seconds: 30,
      },
    });
    const decided = await recordDecision(
      agent,
      claim.claim_id,
      decision.decision,
      decision.payout,
    );
    expect(decided.ok()).toBe(true);
  }
  await agent.post(`/api/runs/${runId}/finish`);

  await page.goto("/#/scoreboard");
  const row = page
    .getByRole("table", { name: "The evaluations" })
    .getByRole("row")
    .filter({
      has: page.getByRole("link", {
        name: `Evaluation ${String(evaluation.number)}`,
        exact: true,
      }),
    });
  await expect(row.getByRole("cell")).toHaveText([
    /^Evaluation \d+Version 1: global\.amazon\.ergo-1\.0, its default effort$/,
    "Held-out set, 5 tiny claims",
    "5",
    "Finished",
    "80%",
    "80%",
    // Graded by the judge's stand-in as the evaluation finished.
    "2.00 of 3",
    "$1,500.00",
    straightThrough,
    "$0.0500",
    // What the judge's stand-in cost, on whichever judge is chosen.
    /^\$0\.\d{4}$/,
    "$0.0100",
    "30.0 s",
    /^\d+\.\d s$/,
  ]);

  await row.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`#/scoreboard/${runId}$`));
  await expect(
    page.getByRole("heading", {
      name: `Evaluation ${String(evaluation.number)}`,
    }),
  ).toBeVisible();
  const claims = page
    .getByRole("table", { name: "The evaluation's claims" })
    .locator("tbody tr");
  await expect(claims).toHaveCount(5);
  const misses = claims.filter({ hasText: "Miss" });
  await expect(misses).toHaveCount(1);
  await expect(misses).toContainText(wrong.claim_id);
  await expect(misses).toContainText(
    "Approved $1,500.00DeclinedMissB 2.00YesNo",
  );

  await misses.getByRole("link", { name: wrong.claim_id }).click();
  await expect(
    page.getByRole("heading", { name: wrong.claim_id }),
  ).toBeVisible();
  await expect(page.locator(".page-title")).toContainText(
    "Waiting for sign-off",
  );
  await expect(
    page.getByText(
      `This claim is a copy of ${wrong.copy_of} for evaluation ${String(evaluation.number)}.`,
    ),
  ).toBeVisible();
  const decision = page.getByRole("region", { name: "Decision" });
  await expect(decision).toContainText(
    "The payment of $1,500.00 is held for a sign-off, which nobody gives a copy.",
  );
  await expect(decision.getByRole("button")).toHaveCount(0);

  const after = await queue(page);
  expect(after).toEqual(before);
});

test("the button that starts an evaluation stops it at once", async ({
  page,
  agent,
  asked,
}) => {
  await page.goto("/#/scoreboard");
  const start = page.getByRole("button", { name: "Start an evaluation" });
  const stop = page.getByRole("button", { name: "Stop evaluation" });
  await page.getByLabel("The five tiny claims").check();
  await start.click();
  await expect(stop).toBeVisible();
  await expect(start).toHaveCount(0);

  await stop.click();
  await expect(start).toBeEnabled();
  await expect(
    page
      .getByRole("table", { name: "The evaluations" })
      .getByRole("row")
      .nth(1),
  ).toContainText("Stopped");

  const [work] = asked as { run_id: string }[];
  const run = await agent.get(`/api/runs/${String(work?.run_id)}`);
  expect(await run.json()).toMatchObject({
    status: "stopped",
    stopped_because: "Dana Whitfield stopped the evaluation",
    may_start: false,
  });
});
