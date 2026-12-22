import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { Step } from "./api";
import { ContextUsed } from "./ContextUsed";
import { Steps } from "./Steps";
import { step } from "./testing";

afterEach(cleanup);

const GLOSSARY = {
  file: "glossary.yaml",
  system: "The policy wording, version 2026.1",
  owner: "Legal",
  reviewed: "2026-09-01",
};
const WORDING = {
  file: "policy_wording.md",
  system: "Published policy documents",
  owner: "Legal",
  reviewed: "2026-09-01",
};
const MANUAL = {
  file: "claims_manual.md",
  system: "Claims operations",
  owner: "Head of claims operations",
  reviewed: "2026-09-01",
};

function lookup(stepId: number, tool: string, asked: object, answer: object) {
  return step({
    step_id: stepId,
    kind: "lookup",
    name: tool,
    content: JSON.stringify({ tool, asked, answer }),
  });
}

const sectionRead = (stepId: number) =>
  lookup(
    stepId,
    "read_section",
    { document: "policy_wording", number: 3 },
    {
      document: "policy_wording",
      number: 3,
      title: "Trip Delay",
      text: "## 3. Trip Delay",
      sources: [WORDING],
    },
  );

const unattended = (stepId: number) =>
  lookup(
    stepId,
    "lookup_term",
    { term: "unattended" },
    { term: "Unattended", definition: "Out of sight.", sources: [GLOSSARY] },
  );

function stepItems() {
  const steps = within(screen.getByRole("list", { name: "Steps" }));
  return steps
    .getAllByRole("listitem")
    .filter((item) => item.classList.contains("step"));
}

it("says what each lookup looked up and where it came from", () => {
  const steps = [
    unattended(1),
    sectionRead(2),
    lookup(3, "describe_fields", { record: "previous_claim" }, { sources: [] }),
    lookup(4, "get_plan", { plan: "premium" }, { sources: [] }),
    lookup(5, "get_claim_rules", {}, { sources: [] }),
    lookup(
      6,
      "search_reference_data",
      { query: "lisbon strike" },
      { sources: [] },
    ),
    lookup(
      7,
      "search_documents",
      { query: "jewelry" },
      { sources: [WORDING, MANUAL] },
    ),
  ];
  render(<Steps steps={steps} />);
  const items = stepItems();
  expect(
    items.map((item) => item.querySelector(".step-label")?.textContent),
  ).toEqual([
    "Looked up the term Unattended",
    "Read section 3 of the policy wording, Trip Delay",
    "Looked up the fields of a previous claim",
    "Looked up the premium plan",
    "Looked up the claim rules",
    "Searched the reference data for “lisbon strike”",
    "Searched the documents for “jewelry”",
  ]);
  expect(items[0]?.querySelector(".step-source")?.textContent).toBe(
    "From the policy wording, version 2026.1",
  );
  expect(items[6]?.querySelector(".step-source")?.textContent).toBe(
    "From published policy documents and claims operations",
  );
  const details = items[0]?.querySelector("details");
  expect(details?.open).toBe(false);
  expect(details?.textContent).toContain('"definition": "Out of sight."');
});

it("groups the context used by its file, with each lookup once", () => {
  const steps = [
    sectionRead(1),
    unattended(2),
    sectionRead(3),
    lookup(
      4,
      "search_documents",
      { query: "jewelry" },
      { sources: [WORDING, MANUAL] },
    ),
  ];
  render(<ContextUsed steps={steps} />);
  const panel = within(screen.getByRole("region", { name: "Context used" }));
  expect(
    panel.getAllByRole("heading", { level: 3 }).map((each) => each.textContent),
  ).toEqual(["policy_wording.md", "glossary.yaml", "claims_manual.md"]);
  const listed = (file: string) =>
    within(panel.getByRole("list", { name: file }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
  expect(listed("policy_wording.md")).toEqual([
    "Read section 3 of the policy wording, Trip Delay",
    "Searched the documents for “jewelry”",
  ]);
  expect(listed("glossary.yaml")).toEqual(["Looked up the term Unattended"]);
  expect(listed("claims_manual.md")).toEqual([
    "Searched the documents for “jewelry”",
  ]);
  expect(
    panel.getByText(
      "The policy wording, version 2026.1. Owned by Legal, reviewed Sep 1, 2026.",
    ),
  ).toBeDefined();
});

it("shows no context used before the agent looks anything up", () => {
  const steps = [step()];
  render(<ContextUsed steps={steps} />);
  expect(screen.queryByRole("heading", { name: "Context used" })).toBeNull();
});

it("shows what memory found and what was saved to it", () => {
  const steps = [
    step({
      step_id: 1,
      kind: "memory_search",
      name: "search_memory",
      content: JSON.stringify({ query: "Rome", found: ["They like Rome."] }),
    }),
    step({
      step_id: 2,
      kind: "memory_search",
      name: "search_memory",
      content: JSON.stringify({ query: "giraffes", found: [] }),
    }),
    step({
      step_id: 3,
      kind: "memory_save",
      name: "memory",
      content: JSON.stringify({
        claim: "Canceled flight. Benefit claimed: trip_delay.",
        decision: "Decision: approve.",
      }),
    }),
  ];
  render(<Steps steps={steps} />);
  const [found, nothing, saved] = stepItems();
  expect(found.textContent).toBe("Searched memory for “Rome”They like Rome.");
  expect(nothing.textContent).toBe(
    "Searched memory for “giraffes”Nothing found.",
  );
  expect(saved.textContent).toBe(
    "Saved to memoryCanceled flight. Benefit claimed: trip_delay.Decision: approve.",
  );
});

const record = (stepId: number, kind: Step["kind"], content = "{}") =>
  step({ step_id: stepId, kind, name: "record_decision", content });

it("sets a refusal apart, with the agent's next attempt", () => {
  const reason = "Claims manual section 14: an approval needs a calculation.";
  const steps = [
    record(1, "tool_call"),
    record(2, "refusal", JSON.stringify({ by: "the app", reason })),
    step({ step_id: 3, name: "calculate_payout" }),
    record(4, "tool_call"),
    record(5, "tool_result"),
    record(6, "tool_call"),
  ];
  render(<Steps steps={steps} />);
  const items = stepItems();
  expect(items[1]?.className).toBe("step step-refusal");
  expect(items[1]?.textContent).toBe(
    `The app refused record_decision${reason}`,
  );
  expect(
    items.map((item) => item.querySelector(".step-label")?.textContent),
  ).toEqual([
    "Called record_decision",
    "The app refused record_decision",
    "Called calculate_payout",
    "Tried again: called record_decision",
    undefined,
    "Called record_decision",
  ]);
});

it("shows a handler's note as a step", () => {
  const note = "Please check the deductible again.";
  const sent = step({
    kind: "send_back",
    name: "Dana Whitfield",
    content: note,
  });
  render(<Steps steps={[sent]} />);
  const [item] = stepItems();
  expect(item.textContent).toBe(`Sent back by Dana Whitfield${note}`);
});

it("labels a refusal by the Gateway as the Gateway's", () => {
  const steps = [
    step({
      kind: "refusal",
      name: "undercover-app___pay_claim",
      content: JSON.stringify({ by: "the Gateway", reason: "Not allowed." }),
    }),
  ];
  render(<Steps steps={steps} />);
  const [refused] = stepItems();
  expect(refused.textContent).toBe(
    "The Gateway refused undercover-app___pay_claimNot allowed.",
  );
});
