import { expect } from "@playwright/test";
import { test } from "./api";

test("a claim's page shows the claim, the policy and the customer", async ({
  page,
}) => {
  await page.goto("/#/claims/CLM-1001");
  await expect(page.getByRole("heading", { name: "CLM-1001" })).toBeVisible();
  await expect(page.getByText(/^My flight home from Rome/)).toBeVisible();
  const items = page.getByRole("table", { name: "Items claimed" });
  await expect(items.locator("tbody tr")).toHaveCount(3);
  await expect(
    page.getByRole("list", { name: "Documents" }).getByRole("listitem"),
  ).toHaveCount(4);
  await expect(page.getByText("UnderCover Premium")).toBeVisible();
  await expect(page.getByText("CLM-0412")).toBeVisible();
});

test("steps appear on a claim in progress without a reload", async ({
  page,
  agent,
}) => {
  const claim = "/api/claims/CLM-1011";
  await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
  await page.goto("/#/claims/CLM-1011");
  await expect(page.getByText("No steps yet.")).toBeVisible();

  const steps = page.getByRole("list", { name: "Steps" }).getByRole("listitem");
  for (const name of ["get_claim", "get_policy", "get_claim_history"]) {
    await agent.post(`${claim}/steps`, {
      data: {
        thread_id: "e2e",
        kind: "tool_call",
        name,
        content: '{"claim_id": "CLM-1011"}',
      },
    });
  }
  await expect(steps).toHaveCount(3);
  await expect(steps.nth(0)).toContainText("get_claim");
  await expect(steps.nth(1)).toContainText("get_policy");
  await expect(steps.nth(2)).toContainText("get_claim_history");
});
