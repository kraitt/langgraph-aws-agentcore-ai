import { expect, test } from "@playwright/test";

test("an old link to the instructions opens the configuration, at version 1", async ({
  page,
}) => {
  await page.goto("/#/instructions");
  await expect(
    page.getByRole("heading", { name: "Configuration", level: 1 }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Configuration" }),
  ).toHaveAttribute("aria-current", "page");
  const current = page.getByRole("region", {
    name: "The current version: version 1",
  });
  await expect(current).toContainText("Amazon Ergo 1.0, its default effort");
  await expect(
    current.getByText(/You are not given the documents themselves/),
  ).toBeVisible();
  await current.getByText("The sections the claim agent can look up").click();
  await expect(
    current
      .getByRole("list", { name: "Claims manual" })
      .getByText(/Repeat claims/),
  ).toBeVisible();
  const versions = page.getByRole("region", { name: "Every version" });
  await expect(versions.locator("tbody tr")).toHaveCount(1);
  await expect(versions.locator("tbody tr")).toContainText("Kept");
  await expect(page.getByRole("main").locator("textarea, input")).toHaveCount(
    0,
  );
});
