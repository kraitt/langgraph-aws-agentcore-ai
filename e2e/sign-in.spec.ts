import type { Page } from "@playwright/test";
import { expect } from "@playwright/test";
import { recordDecision, test } from "./api";
import { MARCUS, PASSWORD } from "./handlers";

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Sign in" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Password").fill(password);
  await form.getByRole("button", { name: "Sign in" }).click();
}

test("signing out goes back to the sign-in form", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".account")).toContainText("Dana Whitfield");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("form", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("navigation")).toHaveCount(0);
});

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a wrong password is refused", async ({ page }) => {
    await signIn(page, MARCUS, "not-the-password");
    await expect(page.getByRole("alert")).toHaveText(
      "That email and password don't match a handler.",
    );
  });

  test("Marcus Oyelaran finds no way to sign off a held payout", async ({
    page,
    agent,
  }) => {
    const claim = "/api/claims/CLM-1003";
    await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
    await recordDecision(agent, "CLM-1003", "approve", 1500);

    await signIn(page, MARCUS, PASSWORD);
    await expect(page.locator(".account")).toContainText("Marcus Oyelaran");
    await page.goto("/#/claims/CLM-1003");
    const decision = page.getByRole("region", { name: "Decision" });
    await expect(decision).toContainText(
      "You can't sign off payouts over $1,000.00. Dana Whitfield can.",
    );
    await expect(decision.getByRole("button")).toHaveCount(0);
  });
});
