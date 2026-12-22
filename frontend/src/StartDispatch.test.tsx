import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StartDispatch } from "./StartDispatch";
import { run, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function agentsAtOnce() {
  return screen.getByLabelText<HTMLInputElement>("Claim agents at once");
}

function start(concurrency: string) {
  fireEvent.change(agentsAtOnce(), { target: { value: concurrency } });
  fireEvent.click(screen.getByRole("button", { name: "Start a dispatch" }));
}

it("starts at 3 and takes 1 to 25 claim agents at once", () => {
  render(<StartDispatch />);
  const input = agentsAtOnce();
  expect(input.value).toBe("3");
  expect([input.type, input.min, input.max, input.step]).toEqual([
    "number",
    "1",
    "25",
    "1",
  ]);
  expect(input.required).toBe(true);
});

it("sends the chosen N and says when the dispatch has started", async () => {
  const fetch = stubFetch({ "POST /api/dispatches": { run_id: "run-1" } });
  render(<StartDispatch />);
  start("5");
  expect((await screen.findByRole("status")).textContent).toBe(
    "The dispatch has started. Its claims show below as they're worked.",
  );
  expect(fetch).toHaveBeenCalledWith(
    "/api/dispatches",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ concurrency: 5 }),
    }),
  );
  expect(screen.queryByRole("alert")).toBeNull();
});

it("shows the refusal while a dispatch is running", async () => {
  const refusal = "A dispatch is already running. Try again once it finishes.";
  stubFetch({
    "POST /api/dispatches": () =>
      Response.json({ detail: refusal }, { status: 409 }),
  });
  render(<StartDispatch />);
  start("3");
  expect((await screen.findByRole("alert")).textContent).toBe(refusal);
  expect(screen.queryByRole("status")).toBeNull();
});

it("says when the agent's service isn't running", async () => {
  const notRunning =
    "The agent's service isn't running. Start it with npm run dev.";
  const fetch = stubFetch({ "POST /api/dispatches": { run_id: "run-1" } });
  render(<StartDispatch />);
  start("3");
  await screen.findByRole("status");
  fetch.mockResolvedValueOnce(
    Response.json({ detail: notRunning }, { status: 503 }),
  );
  start("3");
  expect((await screen.findByRole("alert")).textContent).toBe(notRunning);
  expect(screen.queryByRole("status")).toBeNull();
});

const cancelRoute = "POST /api/dispatches/run-1/cancel";

function button() {
  const [first] = screen.getAllByRole<HTMLButtonElement>("button");
  if (!first) throw new Error("There's no button");
  return { label: first.textContent, disabled: first.disabled, element: first };
}

it.each([
  ["before the first dispatch", null],
  ["once it has finished", run({ status: "finished" })],
  ["once it was stopped", run({ status: "stopped" })],
])("starts a dispatch %s", (_, latest) => {
  render(<StartDispatch run={latest} />);
  expect(button()).toMatchObject({
    label: "Start a dispatch",
    disabled: false,
  });
});

it("cancels the dispatch that's running, with the same button", async () => {
  const fetch = stubFetch({ [cancelRoute]: run({ cancelling: true }) });
  const onChange = vi.fn();
  render(<StartDispatch run={run()} onChange={onChange} />);
  expect(button()).toMatchObject({ label: "Cancel dispatch", disabled: false });
  expect(screen.queryByRole("button", { name: "Start a dispatch" })).toBeNull();

  fireEvent.click(button().element);
  expect(button()).toMatchObject({ label: "Cancelling…", disabled: true });
  await vi.waitFor(() => {
    expect(onChange).toHaveBeenCalledOnce();
  });
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch).toHaveBeenCalledWith(
    "/api/dispatches/run-1/cancel",
    expect.objectContaining({ method: "POST" }),
  );
  // Until the page hears of it, the button doesn't offer to cancel again.
  expect(button()).toMatchObject({ label: "Cancelling…", disabled: true });
});

it("says a dispatch is being cancelled, whoever cancelled it", () => {
  render(<StartDispatch run={run({ cancelling: true })} />);
  expect(button()).toMatchObject({ label: "Cancelling…", disabled: true });
  expect(screen.getByRole("status").textContent).toBe(
    "The dispatch is being cancelled. No more claims start, and the agents are finishing the step they're on.",
  );
});

it("shows why a cancel was refused, and can ask again", async () => {
  const refusal = "The backend is down.";
  stubFetch({
    [cancelRoute]: () => Response.json({ detail: refusal }, { status: 503 }),
  });
  const { rerender } = render(<StartDispatch run={run()} />);
  fireEvent.click(button().element);
  expect((await screen.findByRole("alert")).textContent).toBe(refusal);
  expect(button()).toMatchObject({ label: "Cancel dispatch", disabled: false });

  // It was about that dispatch, not the next.
  rerender(<StartDispatch run={run({ run_id: "run-2" })} />);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("no longer says a dispatch has started once it has finished", async () => {
  stubFetch({ "POST /api/dispatches": { run_id: "run-1" } });
  const { rerender } = render(<StartDispatch run={null} />);
  start("3");
  await screen.findByRole("status");
  rerender(<StartDispatch run={run()} />);
  expect(screen.getByRole("status").textContent).toContain("has started");
  rerender(<StartDispatch run={run({ status: "finished" })} />);
  expect(screen.queryByRole("status")).toBeNull();
});
