import { expect } from "@playwright/test";
import { test } from "./api";

test("a handler reads a table a page at a time, each item opening to its record", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Data" })
    .click();
  const tables = page.getByRole("navigation", { name: "Tables" });
  await tables.getByRole("link", { name: "handlers", exact: true }).click();
  await expect(page).toHaveURL(/#\/data\/handlers$/);

  const handlers = page
    .getByRole("list", { name: "Items in handlers" })
    .getByRole("listitem");
  await expect(handlers).toHaveCount(3);
  const dana = handlers.filter({ hasText: "HND-01" });
  await dana.locator(".data-row").click();
  await dana.getByRole("button", { name: "Show JSON" }).click();
  await expect(dana.locator("pre")).toContainText(
    '"email": "dana.whitfield@undercover.com"',
  );
  await expect(page.getByRole("button", { name: "Next page" })).toBeDisabled();

  await tables.getByRole("link", { name: "claims", exact: true }).click();
  const claims = page
    .getByRole("list", { name: "Items in claims" })
    .getByRole("listitem");
  await expect(claims).toHaveCount(25);
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByText("Page 2")).toBeVisible();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(page.getByText("Page 1")).toBeVisible();
  await expect(claims).toHaveCount(25);
});
