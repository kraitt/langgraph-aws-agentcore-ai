import { expect } from "@playwright/test";
import { test } from "./api";

test("a claim that fails twice is left for a handler", async ({
  page,
  agent,
}) => {
  const claim = "/api/claims/CLM-1020";
  for (const error of ["ReadTimeout", "ModelCallLimitExceededError"]) {
    await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
    await agent.post(`${claim}/failure`, {
      data: { thread_id: "e2e", error },
    });
  }

  await page.goto("/");
  const row = page
    .getByRole("row")
    .filter({ has: page.getByRole("link", { name: "CLM-1020" }) });
  await expect(row.getByText("Left for a handler")).toBeVisible();

  await page.getByRole("link", { name: "CLM-1020" }).click();
  await expect(page.getByText(/so it is left for a handler/)).toBeVisible();
  await expect(page.getByText("This attempt failed")).toHaveCount(2);
});

test("lookups and a refusal show on the claim's page without a reload", async ({
  page,
  agent,
}) => {
  const claim = "/api/claims/CLM-1021";
  await agent.post(`${claim}/start`, { data: { thread_id: "e2e" } });
  await page.goto("/#/claims/CLM-1021");
  await expect(page.getByText("No steps yet.")).toBeVisible();

  const add = (kind: string, name: string, content: object) =>
    agent.post(`${claim}/steps`, {
      data: {
        thread_id: "e2e",
        kind,
        name,
        content: JSON.stringify(content),
      },
    });
  await add("lookup", "lookup_term", {
    tool: "lookup_term",
    asked: { term: "unattended" },
    answer: {
      term: "Unattended",
      definition: "Out of your sight and out of your reach.",
      sources: [
        {
          file: "glossary.yaml",
          system: "The policy wording, version 2026.1",
          owner: "Legal",
          reviewed: "2026-09-01",
        },
      ],
    },
  });
  await add("refusal", "undercover-app___pay_claim", {
    by: "the Gateway",
    reason: "The Policy allows no payment over $1,000.",
  });

  const steps = page.getByRole("list", { name: "Steps" });
  await expect(steps).toContainText("Looked up the term Unattended");
  await expect(steps).toContainText(
    "The Gateway refused undercover-app___pay_claim",
  );
  await expect(page.getByRole("list", { name: "glossary.yaml" })).toHaveText(
    "Looked up the term Unattended",
  );
});
