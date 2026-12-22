import { expect } from "@playwright/test";
import { recordDecision, test } from "./api";

test("the queue shows the latest dispatch's claims as they're worked, then its summary", async ({
  page,
  agent,
  dana,
  asked,
}) => {
  const started = await dana.post("/api/dispatches", {
    data: { concurrency: 2 },
  });
  const { run_id: runId } = (await started.json()) as { run_id: string };
  expect(asked).toEqual([{ operation: "work_run", run_id: runId }]);
  const run = `/api/runs/${runId}`;
  await agent.put(`${run}/claims`, {
    data: { claim_ids: ["CLM-1022", "CLM-1023"] },
  });

  await page.goto("/");
  const panel = page.getByRole("region", { name: /Dispatch/ });
  await expect(panel.getByText("Working")).toBeVisible();
  await expect(panel.getByText(/with 2 claim agents at once/)).toBeVisible();
  const queue = page.getByRole("table", { name: "The claims queue" });
  const row = (claimId: string) =>
    queue
      .getByRole("row")
      .filter({ has: page.getByRole("link", { name: claimId }) });
  await expect(page.getByRole("table")).toHaveCount(1);
  for (const claimId of ["CLM-1022", "CLM-1023"]) {
    await expect(row(claimId)).toHaveClass("in-dispatch");
    await expect(row(claimId)).toContainText("Waiting");
    await expect(row(claimId)).toContainText("0.0 s$0.0000");
  }

  const thread = { thread_id: "e2e-thread" };
  await agent.post("/api/claims/CLM-1022/start", { data: thread });
  await expect(row("CLM-1022")).toContainText("In progress");

  await agent.post("/api/claims/CLM-1022/model-calls", {
    data: {
      ...thread,
      run_id: runId,
      input_tokens: 1200,
      output_tokens: 90,
      cost: 0.0123,
    },
  });
  await agent.post("/api/claims/CLM-1022/work-times", {
    data: {
      ...thread,
      run_id: runId,
      started_at: new Date().toISOString(),
      seconds: 42,
    },
  });
  await recordDecision(agent, "CLM-1022", "decline");
  await expect(row("CLM-1022")).toContainText("DecidedDeclined42.0 s$0.0123");

  await agent.post(`${run}/finish`);
  await expect(panel.getByText("Finished")).toBeVisible();
  await expect(panel.getByText(/^Model cost \$0\.0123\. Took /)).toBeVisible();
  await expect(
    panel.getByText(/against 42\.0 s of the claims' times/),
  ).toBeVisible();
  await expect(
    panel.getByText("Approved 0, declined 1 and referred 0."),
  ).toBeVisible();
});
