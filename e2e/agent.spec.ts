import type { APIRequestContext, Page } from "@playwright/test";
import { expect } from "@playwright/test";
import { recordDecision, test } from "./api";
import { standIn } from "./stand-in";

const GOING = "A dispatch is already running. Try again once it finishes.";

/** Start a dispatch from the queue. */
async function startDispatch(page: Page) {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Start a dispatch" });
  await form.getByRole("button", { name: "Start a dispatch" }).click();
  return form;
}

test("starting a dispatch records it and asks the agent to work it", async ({
  page,
  asked,
}) => {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Start a dispatch" });
  await expect(form.getByLabel("Claim agents at once")).toHaveValue("3");
  await form.getByLabel("Claim agents at once").fill("5");
  await form.getByRole("button", { name: "Start a dispatch" }).click();

  await expect(form.getByRole("status")).toHaveText(
    "The dispatch has started. Its claims show below as they're worked.",
  );
  const run = page.getByRole("region", { name: /Dispatch/ });
  await expect(run.getByText("Working")).toBeVisible();
  await expect(run).toContainText("with 5 claim agents at once");
  expect(asked).toEqual([
    { operation: "work_run", run_id: expect.any(String) },
  ]);
});

test("while a dispatch is going, the queue offers to cancel it, not to start another", async ({
  page,
  dana,
  asked,
}) => {
  await dana.post("/api/dispatches", { data: { concurrency: 3 } });
  await page.goto("/");
  const form = page.getByRole("form", { name: "Start a dispatch" });
  await expect(
    form.getByRole("button", { name: "Cancel dispatch" }),
  ).toBeEnabled();
  await expect(
    form.getByRole("button", { name: "Start a dispatch" }),
  ).toBeHidden();
  const second = await dana.post("/api/dispatches", {
    data: { concurrency: 3 },
  });
  expect([second.status(), await second.json()]).toEqual([
    409,
    { detail: GOING },
  ]);
  expect(asked).toHaveLength(1);
});

test("a cancelled dispatch stops once the agent lets go, and another can start", async ({
  page,
  agent,
  asked,
}) => {
  const form = await startDispatch(page);
  await form.getByRole("button", { name: "Cancel dispatch" }).click();
  const cancelling = form.getByRole("button", { name: "Cancelling…" });
  await expect(cancelling).toBeDisabled();
  await page.reload();
  await expect(cancelling).toBeDisabled();

  await agent.post(`/api/runs/${String(asked[0].run_id)}/finish`);
  const start = form.getByRole("button", { name: "Start a dispatch" });
  await expect(start).toBeEnabled();
  await expect(page.getByRole("region", { name: /Dispatch/ })).toContainText(
    "This dispatch was stopped before it finished. Dana Whitfield cancelled the dispatch.",
  );
  await start.click();
  await expect(
    form.getByRole("button", { name: "Cancel dispatch" }),
  ).toBeEnabled();
  expect(asked).toHaveLength(2);
});

test("a dispatch the agent refuses is stopped, and both say why", async ({
  page,
}) => {
  const refusal = "The agent isn't taking any work.";
  const { close } = await standIn({ refused: refusal });
  try {
    const form = await startDispatch(page);
    await expect(form.getByRole("alert")).toHaveText(refusal);
    const run = page.getByRole("region", { name: /Dispatch/ });
    await expect(run).toContainText(
      `This dispatch was stopped before it finished. ${refusal}`,
    );
  } finally {
    await close();
  }
});

test("with no agent's service, starting a dispatch says it isn't running", async ({
  page,
}) => {
  const form = await startDispatch(page);
  await expect(form.getByRole("alert")).toHaveText(
    "The agent's service isn't running. Start it with npm run dev.",
  );
});

test("starting an evaluation records it and asks the agent to work it", async ({
  page,
  dana,
  asked,
}) => {
  await page.goto("/#/scoreboard");
  const form = page.getByRole("form", { name: "Start an evaluation" });
  await form.getByLabel("Held-out set").check();
  await form.getByLabel("The five tiny claims").check();
  await form.getByLabel("Claim agents at once").fill("5");
  await form.getByRole("button", { name: "Start an evaluation" }).click();

  await expect(form.getByRole("status")).toHaveText(
    "The evaluation has started. It shows below as its claims are worked.",
  );
  const listed = await dana.get("/api/evaluations");
  const [evaluation] = (await listed.json()) as { run_id: string }[];
  expect(evaluation).toMatchObject({
    status: "running",
    eval_set: "held_out",
    tiny: true,
    concurrency: 5,
  });
  expect(asked).toEqual([{ operation: "work_run", run_id: evaluation.run_id }]);
});

test("a sign-off pays the claim, with no agent's service running", async ({
  page,
  agent,
}) => {
  const claim = "/api/claims/CLM-1010";
  await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
  await recordDecision(agent, "CLM-1010", "approve", 1200);

  await page.goto("/#/claims/CLM-1010");
  const decision = page.getByRole("region", { name: "Decision", exact: true });
  await expect(page.getByText("Waiting for sign-off")).toBeVisible();
  await decision.getByRole("button", { name: "Sign off and pay" }).click();

  await expect(page.locator(".page-title")).toContainText("Decided");
  await expect(decision).toContainText(/Paid \$1,200\.00 on .+ at .+ UTC\./);
  await expect(decision).toContainText("Signed off by Dana Whitfield");
  await expect(decision.getByRole("button")).toHaveCount(0);
});

test("sending a claim back with a note waits for the next dispatch", async ({
  page,
  agent,
}) => {
  const claim = "/api/claims/CLM-1008";
  const note = "Please check the deductible again.";
  await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
  await recordDecision(agent, "CLM-1008", "approve", 1200);

  await page.goto("/#/claims/CLM-1008");
  const decision = page.getByRole("region", { name: "Decision", exact: true });
  await decision.getByRole("button", { name: "Send back" }).click();
  await decision.getByLabel("What should the agent look at again?").fill(note);
  await decision
    .getByRole("button", { name: "Send back to the agent" })
    .click();

  await expect(page.locator(".page-title")).toContainText("Sent back");
  await expect(decision).toContainText("waiting for the next dispatch");
  const sentBack = page.getByRole("region", { name: "Decisions sent back" });
  await expect(sentBack).toContainText("Approval of $1,200.00");
  await expect(sentBack).toContainText(note);
  const steps = page.getByRole("list", { name: "Steps" });
  await expect(steps).toContainText(`Sent back by Dana Whitfield${note}`);
});

const CHANGE = {
  instructions: "Read the section before you decide.",
  model: "anthropic.claude-opus-4-6-v1",
  reasoning_effort: "low",
  reason: "Most mistakes missed the section.",
};

/** Start a round as Dana, and return its id. */
async function startRound(dana: APIRequestContext) {
  const started = await dana.post("/api/rounds");
  return ((await started.json()) as { round_id: string }).round_id;
}

/** Propose a change as the improver does, and return the proposal's id. */
async function propose(agent: APIRequestContext, round: string) {
  const response = await agent.post(`/api/improver/rounds/${round}/proposal`, {
    data: { tool: "propose_change", args: CHANGE },
  });
  const { proposal } = (await response.json()) as {
    proposal: { proposal_id: string };
  };
  return proposal.proposal_id;
}

/** Approve the change that's waiting, and return the dialog that asks first. */
async function approve(page: Page) {
  await page.getByRole("button", { name: "Approve" }).click();
  const dialog = page.getByRole("dialog", { name: "Approve the change?" });
  await dialog.getByRole("button", { name: "Approve the change" }).click();
  return dialog;
}

test("starting a round from the page header asks the agent to work it", async ({
  page,
  asked,
}) => {
  await page.goto("/#/improvement");
  await page.getByRole("button", { name: "Start a round" }).click();
  await expect
    .poll(() => asked)
    .toEqual([{ operation: "work_round", round_id: expect.any(String) }]);
});

test("approving and rejecting a proposal carry the round on", async ({
  page,
  agent,
  dana,
  asked,
}) => {
  const round_id = await startRound(dana);
  const rejected = await propose(agent, round_id);
  await page.goto("/#/improvement");
  const proposal = page.getByRole("region", {
    name: "A change is waiting for approval",
  });
  await expect(proposal.getByText(CHANGE.reason)).toBeVisible();
  await proposal.getByRole("button", { name: "Reject" }).click();
  const reason = proposal.getByLabel("Why reject it?");
  await reason.fill("Keep the instructions short.");
  await proposal.getByRole("button", { name: "Reject the change" }).click();
  await expect(proposal).toBeHidden();
  const rounds = page.getByRole("region", { name: "Rounds" });
  await expect(rounds).toContainText(
    /Dana Whitfield rejected the change, .+: Keep the instructions short\./,
  );

  const approved = await propose(agent, round_id);
  await expect(proposal).toBeVisible();
  await expect(await approve(page)).toBeHidden();
  await expect(rounds).toContainText(
    /Dana Whitfield approved the change, .+ at .+ UTC/,
  );
  const carried = { operation: "carry_round_on", round_id };
  expect(asked).toEqual([
    { operation: "work_round", round_id },
    { ...carried, proposal_id: rejected },
    { ...carried, proposal_id: approved },
  ]);
});

test("an approval is refused while a dispatch is going", async ({
  page,
  agent,
  dana,
  asked,
}) => {
  await propose(agent, await startRound(dana));
  await dana.post("/api/dispatches", { data: { concurrency: 3 } });
  await page.goto("/#/improvement");
  const dialog = await approve(page);
  await expect(dialog.getByRole("alert")).toHaveText(GOING);
  expect(asked).toHaveLength(2);
});
