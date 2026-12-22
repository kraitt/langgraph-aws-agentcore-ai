import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StartEvaluation } from "./StartEvaluation";
import { evaluation, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const choice = (label: string) =>
  screen.getByLabelText<HTMLInputElement>(label);

function agentsAtOnce() {
  return screen.getByLabelText<HTMLInputElement>("Claim agents at once");
}

function start() {
  fireEvent.click(screen.getByRole("button", { name: "Start an evaluation" }));
}

it("starts on the whole evaluation set, with 5 of 1 to 25 claim agents at once", () => {
  render(<StartEvaluation onChange={vi.fn()} />);
  expect(choice("Evaluation set").checked).toBe(true);
  expect(choice("Held-out set").checked).toBe(false);
  expect(choice("All 25 claims").checked).toBe(true);
  expect(choice("The five tiny claims").checked).toBe(false);
  const input = agentsAtOnce();
  expect([input.value, input.min, input.max, input.step]).toEqual([
    "5",
    "1",
    "25",
    "1",
  ]);
  expect(input.required).toBe(true);
});

it("sends the set, whole or tiny, and N, and says when it has started", async () => {
  const fetch = stubFetch({ "POST /api/evaluations": { run_id: "run-1" } });
  render(<StartEvaluation onChange={vi.fn()} />);
  fireEvent.click(choice("Held-out set"));
  fireEvent.click(choice("The five tiny claims"));
  fireEvent.change(agentsAtOnce(), { target: { value: "3" } });
  start();
  expect((await screen.findByRole("status")).textContent).toBe(
    "The evaluation has started. It shows below as its claims are worked.",
  );
  expect(fetch).toHaveBeenCalledWith(
    "/api/evaluations",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        eval_set: "held_out",
        tiny: true,
        concurrency: 3,
      }),
    }),
  );
});

it("sends the whole evaluation set", async () => {
  const fetch = stubFetch({ "POST /api/evaluations": { run_id: "run-1" } });
  render(<StartEvaluation onChange={vi.fn()} />);
  fireEvent.click(choice("Held-out set"));
  fireEvent.click(choice("Evaluation set"));
  fireEvent.click(choice("The five tiny claims"));
  fireEvent.click(choice("All 25 claims"));
  start();
  await screen.findByRole("status");
  expect(fetch).toHaveBeenCalledWith(
    "/api/evaluations",
    expect.objectContaining({
      body: JSON.stringify({
        eval_set: "evaluation",
        tiny: false,
        concurrency: 5,
      }),
    }),
  );
});

it("shows the refusal while a run is going", async () => {
  const refusal = "A dispatch is already running. Try again once it finishes.";
  stubFetch({
    "POST /api/evaluations": () =>
      Response.json({ detail: refusal }, { status: 409 }),
  });
  render(<StartEvaluation onChange={vi.fn()} />);
  start();
  expect((await screen.findByRole("alert")).textContent).toBe(refusal);
  expect(screen.queryByRole("status")).toBeNull();
});

const stopRoute = "POST /api/evaluations/eval-1/stop";
const running = evaluation({ status: "running", finished_at: null });
const stopped = evaluation({ status: "stopped", finished_at: null });

const button = (name: string) =>
  screen.queryByRole<HTMLButtonElement>("button", { name });

it.each([
  ["before the first evaluation", undefined],
  ["once it has finished", evaluation()],
  ["once it was stopped", stopped],
])("starts an evaluation %s", (_, latest) => {
  render(<StartEvaluation latest={latest} onChange={vi.fn()} />);
  expect(button("Start an evaluation")?.disabled).toBe(false);
  expect(button("Stop evaluation")).toBeNull();
});

it("stops the evaluation that's running, with the same button", async () => {
  const fetch = stubFetch({ [stopRoute]: stopped });
  const onChange = vi.fn();
  const { rerender } = render(
    <StartEvaluation latest={running} onChange={onChange} />,
  );
  expect(button("Start an evaluation")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Stop evaluation" }));
  expect(button("Stopping…")?.disabled).toBe(true);
  await vi.waitFor(() => {
    expect(onChange).toHaveBeenCalledOnce();
  });
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch).toHaveBeenCalledWith(
    "/api/evaluations/eval-1/stop",
    expect.objectContaining({ method: "POST" }),
  );

  rerender(<StartEvaluation latest={stopped} onChange={onChange} />);
  expect(button("Start an evaluation")?.disabled).toBe(false);
});

it("shows why a stop was refused, and can ask again", async () => {
  const refusal = "You can't stop a round's evaluation. Dana Whitfield can.";
  stubFetch({
    [stopRoute]: () => Response.json({ detail: refusal }, { status: 403 }),
  });
  render(<StartEvaluation latest={running} onChange={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Stop evaluation" }));
  expect((await screen.findByRole("alert")).textContent).toBe(refusal);
  expect(button("Stop evaluation")?.disabled).toBe(false);
});

it("says that stopping a round's evaluation stops the round", () => {
  const note = /Stopping it stops the round too/;
  const { rerender } = render(
    <StartEvaluation latest={running} onChange={vi.fn()} />,
  );
  expect(screen.queryByText(note)).toBeNull();
  rerender(
    <StartEvaluation
      latest={{ ...running, round_id: "round-1" }}
      onChange={vi.fn()}
    />,
  );
  expect(screen.getByText(note)).toBeDefined();
});
