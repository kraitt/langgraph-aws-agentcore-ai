import { expect, test as setup } from "@playwright/test";
import { DANA, DANA_SESSION, PASSWORD } from "./handlers";

setup("sign in as Dana Whitfield", async ({ page }) => {
  await page.goto("/");
  const form = page.getByRole("form", { name: "Sign in" });
  await form.getByLabel("Email").fill(DANA);
  await form.getByLabel("Password").fill(PASSWORD);
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator(".account")).toContainText("Dana Whitfield");
  await page.context().storageState({ path: DANA_SESSION });
});
