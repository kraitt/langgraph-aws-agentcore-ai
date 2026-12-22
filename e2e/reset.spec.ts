import { expect } from "@playwright/test";
import { test } from "./api";

test("Reset claims starts the queue over", async ({ page, agent }) => {
  await agent.post("/api/claims/CLM-1001/start", {
    data: { thread_id: "e2e-reset" },
  });
  await page.goto("/");
  const row = page
    .getByRole("table", { name: "The claims queue" })
    .getByRole("row")
    .filter({ has: page.getByRole("link", { name: "CLM-1001" }) });
  await expect(row).toContainText("In progress");

  await page.getByRole("button", { name: "Reset claims" }).click();
  const dialog = page.getByRole("dialog", { name: "Reset the claims?" });
  await dialog.getByRole("button", { name: "Reset claims" }).click();
  // It reads and writes many records, which takes moto's server a while.
  await expect(dialog).toBeHidden({ timeout: 60_000 });
  await expect(row).toContainText("Waiting");
});

test("Reset improvement clears the rounds and leaves the claims queue", async ({
  page,
  agent,
  dana,
  asked,
}) => {
  await agent.post("/api/claims/CLM-1002/start", {
    data: { thread_id: "e2e-reset-improvement" },
  });
  const started = await dana.post("/api/rounds");
  const { round_id } = (await started.json()) as { round_id: string };
  expect(asked).toEqual([{ operation: "work_round", round_id }]);
  await page.goto("/#/improvement");
  const rounds = page.getByRole("region", { name: "Rounds" });
  await expect(rounds.getByRole("table")).toBeVisible();

  const reset = page.getByRole("button", { name: "Reset improvement" });
  await reset.click();
  const dialog = page.getByRole("dialog", { name: "Reset improvement?" });
  const confirm = dialog.getByRole("button", { name: "Reset improvement" });
  await confirm.click();
  await expect(dialog.getByRole("alert")).toContainText(
    /The improver is working on round \d+\./,
  );
  await dialog.getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: "Stop the round" }).click();
  const stop = page.getByRole("dialog", { name: /Stop round \d+\?/ });
  await stop.getByRole("button", { name: "Stop the round" }).click();
  await expect(rounds).toContainText("Stopped by Dana Whitfield");
  await reset.click();
  await confirm.click();
  await expect(dialog).toBeHidden({ timeout: 60_000 });
  await expect(rounds).toContainText("No rounds yet.");
  const claim = await agent.get("/api/claims/CLM-1002");
  expect(await claim.json()).toMatchObject({ status: "in_progress" });
});
