import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Configuration } from "./Configuration";
import { models, scores, stubFetch, stubFetchDown, version } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const SECOND = version({
  version: 2,
  instructions: "# Working a claim\n\nRead the policy first.",
  model: "global.amazon.ergo-1.0",
  reasoning_effort: "default",
  status: "kept",
  current: true,
  proposed_from: 1,
  reason: "The agent skipped the policy on baggage claims.",
  round_id: "round-1",
  approved_by: "H-01",
  approved_by_name: "Dana Whitfield",
  approved_at: "2026-12-07T10:15:00+00:00",
  diff: [
    { kind: "hunk", text: "@@ -1,3 +1,3 @@" },
    { kind: "context", text: "# Working a claim" },
    { kind: "removed", text: "Read the claim." },
    { kind: "added", text: "Read the policy first." },
  ],
});
const THIRD = version({
  version: 3,
  status: "rolled_back",
  current: false,
  proposed_from: 2,
  reason: "Try a shorter prompt.",
  diff: [],
  model: "global.amazon.ergo-1.0",
  reasoning_effort: "default",
  instructions: SECOND.instructions,
});

function routes(versions = [THIRD, SECOND, version({ current: false })]) {
  return {
    "/api/configuration/versions": versions,
    "/api/models": models,
    "/api/documents/policy_wording/sections": [
      { number: 3, title: "Trip Delay", topics: [] },
    ],
    "/api/documents/claims_manual/sections": [
      { number: 7, title: "Interpretation notes", topics: ["Wild animals"] },
    ],
  };
}

it("shows the current version with its model, effort and instructions", async () => {
  stubFetch(routes());
  render(<Configuration />);
  expect(
    await screen.findByRole("heading", { name: "Configuration", level: 1 }),
  ).toBeDefined();
  expect(screen.getByText(/What the claim agent works from/)).toBeDefined();
  const current = within(
    await screen.findByRole("region", {
      name: "The current version: version 2",
    }),
  );
  expect(
    current.getByText(/Amazon Ergo 1\.0, its default effort/),
  ).toBeDefined();
  expect(
    current.getByText("Dana Whitfield, Dec 7, 2026 at 10:15 AM UTC"),
  ).toBeDefined();
  expect(current.getByText(/Read the policy first\./)).toBeDefined();
  const contents = current
    .getByText("The sections the claim agent can look up")
    .closest("details");
  expect(contents?.open).toBe(false);
  expect(
    within(current.getByRole("list", { name: "Claims manual" })).getByRole(
      "listitem",
    ).textContent,
  ).toBe("Interpretation notes: Wild animals");
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("lists every version, newest first, with its status", async () => {
  stubFetch(routes());
  render(<Configuration />);
  const table = within(
    await screen.findByRole("region", { name: "Every version" }),
  );
  const rows = table.getAllByRole("row").slice(1);
  expect(
    rows.map((row) => {
      const cells = within(row).getAllByRole("cell");
      return [cells[0]?.textContent, cells[1]?.textContent];
    }),
  ).toEqual([
    ["3", "Rolled back"],
    ["2Current", "Kept"],
    ["1", "Kept"],
  ]);
  expect(within(rows[2]).getByText("From the seed data")).toBeDefined();
  expect(within(rows[2]).getByText("The first version")).toBeDefined();
});

it("gives each version its held-out scores, or a dash before any", async () => {
  const scored = {
    ...SECOND,
    held_out: scores({ accuracy: 0.98, grade: 1.8 }),
  };
  stubFetch(routes([scored, version({ current: false })]));
  render(<Configuration />);
  const table = await screen.findByRole("region", { name: "Every version" });
  const rows = within(table).getAllByRole("row").slice(1);
  const cells = (row: HTMLElement) =>
    within(row)
      .getAllByRole("cell")
      .slice(3, 7)
      .map((cell) => cell.textContent);
  expect(rows.map(cells)).toEqual([
    ["98%", "1.80 of 3", "$0.0012", "20.0 s"],
    ["—", "—", "—", "—"],
  ]);
});

it("shows a version's diff with its additions and removals marked", async () => {
  stubFetch(routes());
  render(<Configuration />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Changes in version 2" }),
  );
  const changes = within(
    screen.getByRole("region", {
      name: "Version 2's changes from version 1",
    }),
  );
  expect(changes.getByText(/The model changes from/).textContent).toMatch(
    /Claude Opus 4\.6, low effort.*to Amazon Ergo 1\.0, its default effort/,
  );
  const lines = changes.getAllByRole("listitem");
  expect(lines.map((line) => [line.className, line.textContent])).toEqual([
    ["diff-hunk", "Around line 1"],
    ["diff-context", " # Working a claim"],
    ["diff-removed", "−Removed: Read the claim."],
    ["diff-added", "+Added: Read the policy first."],
  ]);
});

it("says when Amazon Bedrock no longer has a version's instructions", async () => {
  stubFetch({
    "/api/configuration/versions": [
      version({ version: 2, proposed_from: 1, instructions: "Read it." }),
      version({ version: 1, current: false, instructions: null }),
    ],
    "/api/models": [],
    "/api/documents/policy_wording/sections": [],
    "/api/documents/claims_manual/sections": [],
  });
  render(<Configuration />);
  expect(
    await screen.findByText(/no longer has version 1's instructions/),
  ).toBeDefined();
  expect(screen.queryByText(/instructions are the same/)).toBeNull();
});

it("says when a version's instructions are unchanged, or it's the first", async () => {
  stubFetch(routes());
  render(<Configuration />);
  expect(
    await screen.findByText("The instructions are the same as version 2's."),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Changes in version 1" }));
  expect(screen.getByText(/Version 1 is the first version/)).toBeDefined();
  expect(
    screen
      .getByRole("button", { name: "Changes in version 1" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("names a model that's no longer allowed by its id", async () => {
  stubFetch({
    ...routes([version({ model: "deepseek/deepseek-v4.1-flash" })]),
  });
  render(<Configuration />);
  const current = within(
    await screen.findByRole("region", {
      name: "The current version: version 1",
    }),
  );
  expect(
    current.getByText("deepseek/deepseek-v4.1-flash, low effort"),
  ).toBeDefined();
});

it("says when the configuration can't be loaded, and while it loads", async () => {
  stubFetchDown();
  render(<Configuration />);
  expect(screen.getByRole("status").textContent).toBe(
    "Loading the configuration…",
  );
  expect((await screen.findByRole("alert")).textContent).toMatch(
    /^The configuration can't be loaded/,
  );
});
