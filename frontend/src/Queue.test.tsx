import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Queue } from "./Queue";
import {
  claimSummary,
  run,
  runClaim,
  stubFetch,
  stubFetchDown,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const queue = [
  claimSummary({ claim_id: "CLM-1001" }),
  claimSummary({ claim_id: "CLM-1002", status: "in_progress" }),
  claimSummary({
    claim_id: "CLM-1003",
    status: "awaiting_sign_off",
    amount_claimed: 1850.5,
    decision: "approve",
    payout: 1500,
  }),
  claimSummary({
    claim_id: "CLM-1004",
    claim_type: "emergency_medical",
    status: "decided",
    decision: "decline",
    payout: 0,
  }),
];

async function row(claimId: string) {
  const link = await screen.findByRole("link", { name: claimId });
  const tableRow = link.closest("tr");
  if (!tableRow) throw new Error(`${claimId} is not in a table row`);
  return within(tableRow);
}

it("lists the claims in queue order with links to each", async () => {
  stubFetch({ "/api/claims": queue });
  render(<Queue />);
  const links = await screen.findAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual([
    "CLM-1001",
    "CLM-1002",
    "CLM-1003",
    "CLM-1004",
  ]);
  expect(links[0]?.getAttribute("href")).toBe("#/claims/CLM-1001");
});

it("shows each claim's state, decision and amounts", async () => {
  stubFetch({ "/api/claims": queue });
  render(<Queue />);
  const waiting = await row("CLM-1001");
  expect(waiting.getByText("Waiting")).toBeDefined();
  expect(waiting.getByText("Maya Patel")).toBeDefined();
  expect(waiting.getByText("Trip delay")).toBeDefined();
  expect(waiting.getByText("Jun 24, 2026")).toBeDefined();
  expect(waiting.getByText("$420.00")).toBeDefined();
  expect((await row("CLM-1002")).getByText("In progress")).toBeDefined();
  const signOff = await row("CLM-1003");
  expect(signOff.getByText("Waiting for sign-off")).toBeDefined();
  expect(signOff.getByText("Approval pending")).toBeDefined();
  expect(signOff.queryByText("Approved")).toBeNull();
  expect(signOff.getByText("$1,850.50")).toBeDefined();
  expect(signOff.getByText("$1,500.00")).toBeDefined();
  const declined = await row("CLM-1004");
  expect(declined.getByText("Decided")).toBeDefined();
  expect(declined.getByText("Declined")).toBeDefined();
  expect(declined.getByText("Emergency medical")).toBeDefined();
});

it("counts the claims in each state", async () => {
  stubFetch({
    "/api/claims": [...queue, claimSummary({ claim_id: "CLM-1005" })],
  });
  render(<Queue />);
  const counts = within(
    await screen.findByRole("list", { name: "Claims by state" }),
  );
  const items = counts.getAllByRole("listitem").map((item) => item.textContent);
  expect(items).toEqual([
    "2 Waiting",
    "1 In progress",
    "1 Waiting for sign-off",
    "0 Sent back",
    "1 Decided",
    "0 Left for a handler",
  ]);
});

it("shows a claim left for a handler", async () => {
  stubFetch({
    "/api/claims": [claimSummary({ status: "left_for_handler", failures: 2 })],
  });
  render(<Queue />);
  expect((await row("CLM-1001")).getByText("Left for a handler")).toBeDefined();
  const counts = within(screen.getByRole("list", { name: "Claims by state" }));
  const items = counts.getAllByRole("listitem").map((item) => item.textContent);
  expect(items).toContain("1 Left for a handler");
});

it("shows a claim sent back to the agent", async () => {
  stubFetch({ "/api/claims": [claimSummary({ status: "sent_back" })] });
  render(<Queue />);
  const pill = (await row("CLM-1001")).getByText("Sent back");
  expect(pill.className).toBe("pill status-sent_back");
});

it("has the form to start a dispatch, above the latest dispatch", async () => {
  stubFetch({ "/api/claims": queue });
  render(<Queue />);
  const form = await screen.findByRole("form", { name: "Start a dispatch" });
  expect(within(form).getByLabelText("Claim agents at once")).toBeDefined();
  expect(
    within(form).getByRole("button", { name: "Start a dispatch" }),
  ).toBeDefined();
});

function headers() {
  return screen
    .getAllByRole("columnheader")
    .map((header) => header.textContent);
}

it("shows the latest dispatch's claims in the queue's one table, with their time and cost", async () => {
  stubFetch({
    "/api/claims": queue,
    "/api/dispatches/latest": run({
      claims: [
        runClaim({ claim_id: "CLM-1002", status: "in_progress", cost: 0.004 }),
        runClaim({
          claim_id: "CLM-1003",
          status: "awaiting_sign_off",
          cost: 0.0123,
          seconds: 41.5,
        }),
      ],
    }),
  });
  render(<Queue />);
  expect(
    await screen.findByRole("heading", { name: /Dispatch 1/ }),
  ).toBeDefined();
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(headers()).toEqual([
    "Claim",
    "Customer",
    "Type",
    "Submitted",
    "Claimed",
    "Status",
    "Decision",
    "Payout",
    "Time",
    "Cost",
  ]);
  const cells = async (claimId: string) =>
    (await row(claimId)).getAllByRole("cell").map((cell) => cell.textContent);
  expect((await cells("CLM-1002")).slice(-2)).toEqual(["0.0 s", "$0.0040"]);
  expect((await cells("CLM-1003")).slice(-2)).toEqual(["41.5 s", "$0.0123"]);
  expect((await cells("CLM-1001")).slice(-2)).toEqual(["", ""]);
  const tableRow = (id: string) =>
    screen.getByRole("link", { name: id }).closest("tr")?.className;
  expect(tableRow("CLM-1002")).toBe("in-dispatch");
  expect(tableRow("CLM-1003")).toBe("in-dispatch");
  expect(tableRow("CLM-1001")).toBe("");
});

it("has no dispatch panel or columns before the first dispatch", async () => {
  stubFetch({ "/api/claims": queue, "/api/dispatches/latest": null });
  render(<Queue />);
  await screen.findByRole("table");
  await act(() => Promise.resolve());
  expect(screen.queryByRole("heading", { name: /Dispatch/ })).toBeNull();
  expect(headers()).not.toContain("Time");
  expect(headers()).not.toContain("Cost");
});

it("updates a dispatch claim's time and cost as it's worked", async () => {
  vi.useFakeTimers();
  const latest = { current: run({ claims: [runClaim()] }) };
  stubFetch({
    "/api/claims": [claimSummary()],
    "/api/dispatches/latest": () => Response.json(latest.current),
  });
  render(<Queue />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const last = () =>
    within(screen.getByRole("table"))
      .getAllByRole("cell")
      .slice(-2)
      .map((cell) => cell.textContent);
  expect(last()).toEqual(["0.0 s", "$0.0000"]);
  latest.current = run({
    claims: [runClaim({ status: "in_progress", seconds: 12, cost: 0.002 })],
  });
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(last()).toEqual(["12.0 s", "$0.0020"]);
});

it("starts, cancels, then starts again with one button, as the dispatch goes", async () => {
  vi.useFakeTimers();
  const latest = { current: run({ status: "finished" }) };
  stubFetch({
    "/api/claims": [claimSummary()],
    "/api/dispatches/latest": () => Response.json(latest.current),
    "POST /api/dispatches": () => {
      latest.current = run({ run_id: "run-2" });
      return Response.json({ run_id: "run-2" });
    },
    "POST /api/dispatches/run-2/cancel": () => {
      latest.current = run({ run_id: "run-2", cancelling: true });
      return Response.json(latest.current);
    },
  });
  render(<Queue />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const button = () =>
    within(
      screen.getByRole("form", { name: "Start a dispatch" }),
    ).getByRole<HTMLButtonElement>("button");
  const click = async () => {
    fireEvent.click(button());
    await act(() => vi.advanceTimersByTimeAsync(0));
  };

  expect(button().textContent).toBe("Start a dispatch");
  await click();
  expect(button().textContent).toBe("Cancel dispatch");
  await click();
  expect([button().textContent, button().disabled]).toEqual([
    "Cancelling…",
    true,
  ]);

  latest.current = run({ run_id: "run-2", status: "stopped" });
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect([button().textContent, button().disabled]).toEqual([
    "Start a dispatch",
    false,
  ]);
});

it("polls every 2 seconds", async () => {
  vi.useFakeTimers();
  stubFetch({ "/api/claims": [claimSummary()] });
  render(<Queue />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const table = within(screen.getByRole("table"));
  expect(table.getByText("Waiting")).toBeDefined();
  stubFetch({ "/api/claims": [claimSummary({ status: "in_progress" })] });
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(table.getByText("In progress")).toBeDefined();
});

it("says when the backend can't be reached", async () => {
  stubFetchDown();
  render(<Queue />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "can't reach the backend",
  );
});

it("says when the backend replies with an error", async () => {
  stubFetch({});
  render(<Queue />);
  expect(await screen.findByRole("alert")).toBeDefined();
});
