import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { RunPanel } from "./RunPanel";
import { run, runClaim } from "./testing";

afterEach(cleanup);

it("shows a working dispatch's settings, cost and time, and no table of its own", () => {
  render(
    <RunPanel
      run={run({
        claims: [runClaim({ cost: 0.0163, seconds: 41.5 })],
        cost: 0.0163,
        seconds: 41.5,
      })}
    />,
  );
  const heading = screen.getByRole("heading", { name: /Dispatch 1/ });
  expect(within(heading).getByText("Working").className).toBe(
    "pill run-running",
  );
  expect(
    screen.getByText(
      "Started Dec 2, 2026, 11:37 AM UTC, with 3 claim agents at once, on anthropic.claude-opus-4-6-v1 at low effort.",
    ),
  ).toBeDefined();
  expect(
    screen.getByText(
      "Model cost $0.0163. The claims' times so far add up to 41.5 s.",
    ),
  ).toBeDefined();
  expect(
    screen.getByText(
      "Its claims are highlighted in the queue below, with each one's time and cost.",
    ),
  ).toBeDefined();
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByRole("heading", { name: "Summary" })).toBeNull();
});

it("shows a finished dispatch's time and its summary from the records", () => {
  render(
    <RunPanel
      run={run({
        status: "finished",
        concurrency: 1,
        model: "deepseek/deepseek-v4.1-flash",
        reasoning_effort: "none",
        finished_at: "2026-12-02T11:40:14+00:00",
        claims: [runClaim()],
        seconds: 400,
        summary: {
          approved: 2,
          declined: 1,
          referred: 0,
          awaiting_sign_off: [{ claim_id: "CLM-1003", payout: 3750 }],
          left_for_handler: ["CLM-1005"],
          in_progress: ["CLM-1002"],
        },
      })}
    />,
  );
  expect(screen.getByText("Finished")).toBeDefined();
  expect(
    screen.getByText(
      /with 1 claim agent at once, on deepseek\/deepseek-v4\.1-flash at no/,
    ),
  ).toBeDefined();
  expect(
    screen.getByText(
      "Model cost $0.0000. Took 3 min 5 s, against 6 min 40 s of the claims' times added up.",
    ),
  ).toBeDefined();
  expect(
    screen.getByText("Approved 2, declined 1 and referred 0."),
  ).toBeDefined();
  expect(
    screen.getByText("Waiting for a sign-off: CLM-1003 ($3,750.00)."),
  ).toBeDefined();
  expect(screen.getByText("Left for a handler: CLM-1005.")).toBeDefined();
  expect(screen.getByText("Still in progress: CLM-1002.")).toBeDefined();
});

it.each([
  ["The agent stopped answering", "The agent stopped answering."],
  [
    "The agent's service isn't running. Start it with npm run dev.",
    "The agent's service isn't running. Start it with npm run dev.",
  ],
])("says why a dispatch was stopped: %s", (stopped_because, said) => {
  render(<RunPanel run={run({ status: "stopped", stopped_because })} />);
  expect(screen.getByText("Stopped")).toBeDefined();
  expect(
    screen.getByText(
      `This dispatch was stopped before it finished. ${said} The next dispatch carries on with any claims left in progress.`,
    ),
  ).toBeDefined();
  expect(screen.queryByText("There were no claims to work.")).toBeNull();
});

it("says when a dispatch had nothing to work", () => {
  render(<RunPanel run={run({ status: "finished" })} />);
  expect(screen.getByText("There were no claims to work.")).toBeDefined();
});

it("says the dispatcher is listing the claims before it has any", () => {
  render(<RunPanel run={run()} />);
  expect(
    screen.getByText("The dispatcher is listing the claims."),
  ).toBeDefined();
});
