import type { APIRequestContext, Page } from "@playwright/test";
import { expect } from "@playwright/test";
import { recordDecision, signedIn, test } from "./api";
import type { Script } from "./copilot-stand-in";
import { copilotStandIn } from "./copilot-stand-in";
import { MARCUS } from "./handlers";

/** Take a claim to an approval held for a handler's sign-off. */
async function held(agent: APIRequestContext, claimId: string, payout: number) {
  await agent.post(`/api/claims/${claimId}/start`, {
    data: { thread_id: "e2e" },
  });
  const decided = await recordDecision(agent, claimId, "approve", payout);
  expect(decided.ok()).toBe(true);
}

/** Ask the Copilot something in the sidebar, with Enter. */
async function ask(page: Page, message: string) {
  const sidebar = page.getByRole("complementary", { name: "Copilot" });
  const box = sidebar.getByRole("textbox", { name: "Ask the Copilot" });
  await box.fill(message);
  await box.press("Enter");
  return sidebar;
}

/** A stand-in Copilot playing the script for the length of a test. */
const withCopilot = async (
  script: Script,
  run: (stand: Awaited<ReturnType<typeof copilotStandIn>>) => Promise<void>,
) => {
  const stand = await copilotStandIn(script);
  try {
    await run(stand);
    expect(stand.problems).toEqual([]);
  } finally {
    await stand.close();
  }
};

test("a turn shows its cards as they come, and pays once Dana signs off", async ({
  page,
  agent,
}) => {
  await held(agent, "CLM-1012", 1200);
  await held(agent, "CLM-1015", 1500);
  const script = {
    sendBack: "CLM-1012",
    refuse: "CLM-1002",
    pauseOn: "CLM-1015",
  };
  await withCopilot(script, async ({ asked }) => {
    await page.goto("/");
    const sidebar = await ask(page, "Sign off one of the held payouts.");
    const queue = page.locator("main");
    const cards = sidebar.getByRole("list", { name: "Steps" }).first();
    await expect(cards.getByRole("listitem")).toHaveText([
      /get_claim CLM-1015/,
      /lookup_term unattended/,
      /send_back CLM-1012/,
      /sign_off CLM-1002Refused/,
      /sign_off CLM-1015/,
    ]);
    const card = sidebar.getByRole("region", {
      name: "Sign off and pay CLM-1015?",
    });
    await expect(card).toContainText("$1,500.00");
    await expect(
      sidebar.getByRole("textbox", { name: "Ask the Copilot" }),
    ).toHaveAttribute("placeholder", "Answer the confirmation first");
    await expect(queue.getByRole("row", { name: /CLM-1012/ })).toContainText(
      "Sent back",
    );

    await card.getByRole("button", { name: "Sign off and pay" }).click();
    const answer = sidebar.locator(".answer");
    await expect(answer.getByRole("table")).toContainText(
      "Signed off and paid",
    );
    const sideways = (element: HTMLElement) =>
      element.scrollWidth - element.clientWidth;
    expect(await sidebar.locator(".copilot-scroll").evaluate(sideways)).toBe(0);
    expect(await answer.locator(".answer-table").evaluate(sideways)).toBe(0);
    const pageScrolls = () =>
      document.documentElement.scrollHeight -
      document.documentElement.clientHeight;
    await page.setViewportSize({ width: 1280, height: 400 });
    expect(await page.evaluate(pageScrolls)).toBe(0);
    await expect(
      answer.getByRole("link", { name: "CLM-1015" }).first(),
    ).toHaveAttribute("href", "#/claims/CLM-1015");
    await expect(sidebar.locator(".small-print")).toContainText(
      "3 model calls",
    );
    const paid = queue.getByRole("row", { name: /CLM-1015/ });
    await expect(paid).toContainText("Decided");
    await expect(paid).toContainText("$1,500.00");
    expect(asked.map(({ operation, answer }) => [operation, answer])).toEqual([
      ["take_turn", undefined],
      ["answer_confirmation", "sign_off"],
    ]);
    expect(asked.every(({ sign_in }) => sign_in.length > 0)).toBe(true);
  });
});

test("the card survives a reload, and Cancel pays nothing", async ({
  page,
  agent,
  dana,
}) => {
  await held(agent, "CLM-1016", 1300);
  await withCopilot({ pauseOn: "CLM-1016" }, async ({ asked }) => {
    await page.goto("/");
    const sidebar = await ask(page, "Sign off CLM-1016.");
    const card = sidebar.getByRole("region", {
      name: "Sign off and pay CLM-1016?",
    });
    await expect(card).toBeVisible();
    await page.reload();
    await card.getByRole("button", { name: "Cancel" }).click();
    await expect(sidebar.locator(".answer")).toContainText(
      "I haven't signed off CLM-1016.",
    );
    await expect(sidebar).toContainText(
      "You chose Cancel for CLM-1016, $1,300.00.",
    );
    expect(asked.at(-1)?.answer).toBe("cancel");
    const claim = await dana.get("/api/claims/CLM-1016");
    expect(await claim.json()).toMatchObject({
      status: "awaiting_sign_off",
      paid_amount: null,
    });
  });
});

test("a new conversation, the earlier ones, and none of them for Marcus", async ({
  page,
  playwright,
  request,
}) => {
  await withCopilot({}, async ({ asked }) => {
    await page.goto("/");
    const sidebar = await ask(page, "What is CLM-1001?");
    await expect(sidebar.locator(".answer")).toContainText(
      "CLM-1001 is in the queue.",
    );
    await sidebar.getByRole("button", { name: "New conversation" }).click();
    await expect(sidebar.getByText("Hello, Dana")).toBeVisible();
    await sidebar
      .getByRole("button", { name: "Earlier conversations" })
      .click();
    const earlier = sidebar.getByRole("navigation", {
      name: "Earlier conversations",
    });
    await earlier.getByRole("button", { name: /What is CLM-1001\?/ }).click();
    await expect(sidebar.locator(".answer")).toContainText(
      "CLM-1001 is in the queue.",
    );

    const marcus = await playwright.request.newContext({
      baseURL: new URL(page.url()).origin,
      extraHTTPHeaders: await signedIn(request, MARCUS),
    });
    const conversationId = asked[0].conversation_id;
    const opened = await marcus.get(`/api/conversations/${conversationId}`);
    expect(opened.status()).toBe(404);
    const his = (await (await marcus.get("/api/conversations")).json()) as {
      conversation_id: string;
    }[];
    expect(his.map((one) => one.conversation_id)).not.toContain(conversationId);
    await marcus.dispose();
  });
});

test("at 1,000 pixels the sidebar opens over the page, and stays collapsed", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1000, height: 800 });
  await page.goto("/");
  const sidebar = page.getByRole("complementary", { name: "Copilot" });
  await expect(sidebar.getByText("Hello, Dana")).toBeVisible();
  const side = await sidebar.boundingBox();
  const main = await page.locator("main").boundingBox();
  expect(side && main && main.x + main.width > side.x).toBe(true);

  await sidebar.getByRole("button", { name: "Collapse the Copilot" }).click();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Open the Copilot" }),
  ).toBeVisible();
  await expect(page.getByText("Hello, Dana")).toHaveCount(0);
});

test("a long page scrolls inside its own area, never the window", async ({
  page,
}) => {
  await page.goto("/#/settings");
  await expect(page.getByLabel(/^Spending limit for a round/)).toBeVisible();
  const windowScrolls = () =>
    document.documentElement.scrollHeight -
    document.documentElement.clientHeight;
  expect(await page.evaluate(windowScrolls)).toBe(0);
});
