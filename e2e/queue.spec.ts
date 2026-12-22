import { expect, test } from "@playwright/test";

test("the queue lists every claim, with CLM-1001 waiting", async ({ page }) => {
  await page.goto("/");
  const rows = page
    .getByRole("table", { name: "The claims queue" })
    .getByRole("row")
    .filter({ has: page.getByRole("link") });
  await expect(rows).toHaveCount(26);
  await expect(rows.first()).toContainText("CLM-1001");
  await expect(rows.last()).toContainText("CLM-1901");
  await expect(
    rows.first().getByText("Waiting", { exact: true }),
  ).toBeVisible();
});

test("clicking a claim opens its page", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "CLM-1001" }).click();
  await expect(page).toHaveURL(/#\/claims\/CLM-1001$/);
});
