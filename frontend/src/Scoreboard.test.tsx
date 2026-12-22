import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Scoreboard } from "./Scoreboard";
import { evaluation, stubFetch, stubFetchDown } from "./testing";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function rows() {
  const table = within(
    await screen.findByRole("table", { name: "The evaluations" }),
  );
  return table
    .getAllByRole("row")
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    );
}

it("lists the evaluations newest first, with each measure", async () => {
  stubFetch({
    "/api/evaluations": [
      evaluation({
        number: 2,
        run_id: "eval-2",
        status: "running",
        eval_set: "evaluation",
        tiny: false,
        concurrency: 25,
        model: "deepseek/deepseek-v4.1-flash",
        reasoning_effort: "none",
        finished_at: null,
        claim_count: 25,
        cost: 0.3075,
        judge_cost: 0.0021,
        measures: {
          decision_accuracy: 0.92,
          accuracy: 0.88,
          cost_of_mistakes: 0,
          straight_through: 1,
          cost_per_claim: 0.0123,
          seconds_per_claim: 75,
          run_seconds: null,
          grade: null,
        },
      }),
      evaluation(),
    ],
  });
  render(<Scoreboard />);
  expect(await rows()).toEqual([
    [
      "Evaluation 2Version 1: deepseek/deepseek-v4.1-flash, no reasoning effort",
      "Evaluation set, 25 claims",
      "25",
      "Working",
      "92%",
      "88%",
      "Not graded",
      "$0.00",
      "100%",
      "$0.3075",
      "$0.0021",
      "$0.0123",
      "1 min 15 s",
      "",
    ],
    [
      "Evaluation 1Version 1: anthropic.claude-opus-4-6-v1, low effort",
      "Held-out set, 5 tiny claims",
      "5",
      "Finished",
      "80%",
      "60%",
      "2.31 of 3",
      "$1,530.00",
      "80%",
      "$0.0500",
      "$0.0004",
      "$0.0100",
      "30.0 s",
      "1 min 5 s",
    ],
  ]);
  expect(
    screen.getByRole("link", { name: "Evaluation 2" }).getAttribute("href"),
  ).toBe("#/scoreboard/eval-2");
  expect(screen.getByText("Working").className).toBe("pill run-running");
});

it("says how many claims an evaluation couldn't complete", async () => {
  stubFetch({ "/api/evaluations": [evaluation({ not_completed: 2 })] });
  render(<Scoreboard />);
  expect((await rows())[0]?.[1]).toBe(
    "Held-out set, 5 tiny claims2 not completed",
  );
});

it("marks a stopped evaluation", async () => {
  stubFetch({
    "/api/evaluations": [evaluation({ status: "stopped", finished_at: null })],
  });
  render(<Scoreboard />);
  expect((await rows())[0]?.[3]).toBe("Stopped");
  expect(screen.getByText("Stopped").className).toBe("pill run-stopped");
});

it("says when there are no evaluations yet", async () => {
  stubFetch({ "/api/evaluations": [] });
  render(<Scoreboard />);
  expect(await screen.findByText(/No evaluations yet/)).toBeDefined();
  expect(
    screen.getByRole("form", { name: "Start an evaluation" }),
  ).toBeDefined();
});

it("says when the backend can't be reached", async () => {
  stubFetchDown();
  render(<Scoreboard />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "can't reach the backend",
  );
});

it("starts, stops, then can start again with one button, as the evaluation goes", async () => {
  vi.useFakeTimers();
  const latest = { current: evaluation() };
  stubFetch({
    "/api/evaluations": () => Response.json([latest.current]),
    "POST /api/evaluations": () => {
      latest.current = evaluation({ run_id: "eval-2", status: "running" });
      return Response.json({ run_id: "eval-2" });
    },
    "POST /api/evaluations/eval-2/stop": () => {
      latest.current = evaluation({ run_id: "eval-2", status: "stopped" });
      return Response.json(latest.current);
    },
  });
  render(<Scoreboard />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const click = async (name: string) => {
    fireEvent.click(screen.getByRole("button", { name }));
    await act(() => vi.advanceTimersByTimeAsync(0));
  };

  await click("Start an evaluation");
  expect(screen.getByRole("status").textContent).toContain("has started");
  // Without waiting for the next poll, both times.
  await click("Stop evaluation");
  expect(
    screen.getByRole("button", { name: "Start an evaluation" }),
  ).toBeDefined();
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByText("Stopped")).toBeDefined();
});
