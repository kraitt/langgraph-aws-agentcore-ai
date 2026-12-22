import { expect, test } from "@playwright/test";

test("Dana Whitfield changes the spending limit for a round through our dialog", async ({
  page,
}) => {
  await page.goto("/#/settings");
  const limit = page.getByLabel(/^Spending limit for a round/);
  await expect(limit).toHaveValue("5");
  await limit.fill("0.75");
  await page.getByRole("button", { name: "Save changes" }).click();

  const dialog = page.getByRole("dialog", { name: "Save these changes?" });
  await expect(dialog.getByRole("listitem")).toHaveText([
    "Spending limit for a round: $5.00 to $0.75",
  ]);
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(dialog).toHaveCount(0);

  const group = page.getByRole("group", { name: "Spending limit for a round" });
  await expect(group).toContainText(
    /Changed by Dana Whitfield on \w{3} \d{1,2}, \d{4} at \d{1,2}:\d{2} [AP]M UTC/,
  );
  await page.reload();
  await expect(page.getByLabel(/^Spending limit for a round/)).toHaveValue(
    "0.75",
  );
});

test("Dana Whitfield changes the claim agent's model, which makes a new version", async ({
  page,
}) => {
  await page.goto("/#/settings");
  const panel = page.getByRole("region", { name: "The claim agent's model" });
  await expect(panel).toContainText("Amazon Ergo 1.0, its default effort");
  const change = panel.getByRole("button", { name: "Change the model" });
  await expect(change).toBeDisabled();
  await panel
    .getByLabel("Model and reasoning effort")
    .selectOption({ label: "Claude Opus 4.6, low effort" });
  await change.click();

  const dialog = page.getByRole("dialog", {
    name: "Change the claim agent's model?",
  });
  await expect(dialog).toContainText(
    "From Amazon Ergo 1.0, its default effort to Claude Opus 4.6, low effort.",
  );
  await dialog.getByRole("button", { name: "Change the model" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    panel.getByText(/^Current: version \d+, Claude Opus 4.6, low effort$/),
  ).toBeVisible();

  await panel.getByRole("link", { name: "configuration" }).click();
  await expect(
    page.getByRole("region", { name: /^The current version: version \d+$/ }),
  ).toContainText("Dana Whitfield chose this model in the settings.");
});

test("Dana Whitfield changes the judge's model, and changes it back", async ({
  page,
}) => {
  await page.goto("/#/settings");
  const panel = page.getByRole("region", { name: "The judge's model" });
  await expect(panel).toContainText("Current: Claude Opus 4.6, low effort");
  for (const name of [
    "Amazon Nova 2 Lite, its default effort",
    "Claude Opus 4.6, low effort",
  ]) {
    await panel
      .getByLabel("Model and reasoning effort")
      .selectOption({ label: name });
    await panel.getByRole("button", { name: "Change the judge" }).click();
    const dialog = page.getByRole("dialog", {
      name: "Change the judge's model?",
    });
    await dialog.getByRole("button", { name: "Change the judge" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(panel.getByText(`Current: ${name}`)).toBeVisible();
  }
  await expect(panel).toContainText(/Changed by Dana Whitfield on /);
});

test("dark mode gives the brand's dark page, and stays after a reload", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/#/settings");
  const body = page.locator("body");
  await expect(body).toHaveCSS("background-color", "rgb(244, 245, 247)");

  await page
    .getByRole("region", { name: "Appearance" })
    .getByLabel("Dark")
    .check();
  await expect(page.locator("html")).toHaveAttribute("data-appearance", "dark");
  await expect(body).toHaveCSS("background-color", "rgb(22, 26, 29)");

  await page.reload();
  await expect(body).toHaveCSS("background-color", "rgb(22, 26, 29)");
  await expect(
    page.getByRole("region", { name: "Appearance" }).getByLabel("Dark"),
  ).toBeChecked();
});
