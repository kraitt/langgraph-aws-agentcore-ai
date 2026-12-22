import { cleanup, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { ClaimPage } from "./ClaimPage";
import { Configuration } from "./Configuration";
import { Data } from "./Data";
import { EvaluationPage } from "./EvaluationPage";
import { Improvement } from "./Improvement";
import { Queue } from "./Queue";
import { Scoreboard } from "./Scoreboard";
import { Settings } from "./Settings";
import {
  claim,
  customer,
  policy,
  scoredEvaluation,
  signedIn,
  stubFetch,
  stubFetchDown,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** The page's one heading at level 1, in the page header with what it's for. */
async function pageHeader(name: string | RegExp) {
  const heading = await screen.findByRole("heading", { name, level: 1 });
  expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  const header = heading.closest("header.page-header");
  if (!header) throw new Error(`${String(name)} isn't in a page header`);
  return {
    lede: header.querySelector(".lede")?.textContent ?? "",
    badge: header.querySelector(".page-title .pill")?.textContent,
  };
}

const pages: [string, ReactElement, string][] = [
  ["Travel Insurance Claims Queue", <Queue />, "Start a dispatch"],
  ["Evaluations", <Scoreboard />, "Each evaluation of the agent"],
  ["Evaluation", <EvaluationPage runId="eval-1" />, "Its measures"],
  ["CLM-1001", <ClaimPage claimId="CLM-1001" />, "its policy and customer"],
  ["Configuration", <Configuration />, "What the claim agent works from"],
  ["Settings", signedIn(<Settings />), "What the claim agent may pay"],
  ["Data", <Data table="claims" />, "Every record in our DynamoDB tables"],
  [
    "Improvement",
    signedIn(<Improvement />),
    "Use self-improvement and recursive",
  ],
];

it.each(pages)(
  "gives the %s page its header, even while it can't load",
  async (title, page, lede) => {
    stubFetchDown();
    render(page);
    expect((await pageHeader(title)).lede).toContain(lede);
  },
);

it("puts a claim's status and summary in its header once it loads", async () => {
  stubFetch({
    "/api/claims/CLM-1001": claim(),
    "/api/claims/CLM-1001/steps": [],
    "/api/policies/POL-2001": policy,
    "/api/customers/CUS-3001": customer,
  });
  render(<ClaimPage claimId="CLM-1001" />);
  await screen.findByText("Waiting");
  const header = await pageHeader("CLM-1001");
  expect(header.badge).toBe("Waiting");
  expect(header.lede).toBe(`${claim().customer_name}: ${claim().summary}`);
});

it("puts an evaluation's status and run in its header once it loads", async () => {
  stubFetch({ "/api/evaluations/eval-1": scoredEvaluation() });
  render(<EvaluationPage runId="eval-1" />);
  const header = await pageHeader("Evaluation 1");
  expect(header.badge).toBe("Finished");
  expect(header.lede).toMatch(
    /^Held-out set, 5 tiny claims, with 5 claim agents at once/,
  );
});
