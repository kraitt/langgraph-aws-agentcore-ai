import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Claim, Step } from "./api";
import { ClaimPage } from "./ClaimPage";
import {
  claim,
  customer,
  handlers,
  marcus,
  policy,
  scoredEvaluation,
  sentBack,
  signedIn,
  step,
  stubFetch,
  stubFetchDown,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stubClaim(record: Claim, steps: Step[] = [], extra = {}) {
  return stubFetch({
    "/api/claims/CLM-1001": record,
    "/api/claims/CLM-1001/steps": steps,
    "/api/policies/POL-2001": policy,
    "/api/customers/CUS-3001": customer,
    "/api/handlers": handlers,
    ...extra,
  });
}

async function decision() {
  return within(await screen.findByRole("region", { name: "Decision" }));
}

it("shows a waiting claim in full, with no decision", async () => {
  stubClaim(claim());
  render(<ClaimPage claimId="CLM-1001" />);
  expect(screen.getByRole("heading", { name: "CLM-1001" })).toBeDefined();
  expect(await screen.findByText("Waiting")).toBeDefined();
  expect(
    screen.getByText("My flight home from Rome was canceled."),
  ).toBeDefined();
  expect(screen.getByText("Jun 18, 2026, Rome, Italy")).toBeDefined();
  const items = within(screen.getByRole("table", { name: "Items claimed" }));
  expect(items.getAllByRole("row")).toHaveLength(5);
  expect(items.getByText("$245.00")).toBeDefined();
  expect(items.getByText("$420.00")).toBeDefined();
  const documents = within(screen.getByRole("list", { name: "Documents" }));
  expect(
    documents.getByText("Hotel Aurelia. Total paid: $245.00."),
  ).toBeDefined();
  expect(screen.getByText("UnderCover Premium")).toBeDefined();
  expect(screen.getByText("Electronics plus")).toBeDefined();
  expect(
    screen.getByText("Rome, Italy, Jun 10, 2026 to Jun 18, 2026"),
  ).toBeDefined();
  expect(screen.getByText("$3,100.00")).toBeDefined();
  expect(screen.getByText("CLM-0412")).toBeDefined();
  expect(
    (await decision()).getByText("The agent hasn't worked this claim yet."),
  ).toBeDefined();
  expect(screen.getByText("No steps yet.")).toBeDefined();
});

it("shows the agent's steps on a claim in progress", async () => {
  stubClaim(claim({ status: "in_progress", thread_id: "thread-1" }), [
    step({ step_id: 1 }),
    step({
      step_id: 2,
      kind: "tool_result",
      content: '{"claim_id":"CLM-1001","story":"My flight"}',
    }),
    step({
      step_id: 3,
      name: "pay_claim",
      content: '{"claim_id": "CLM-1001", "amount": 1500}',
    }),
    step({
      step_id: 4,
      kind: "tool_result",
      name: "pay_claim",
      content: 'Error 403: {"detail":"needs a handler\'s sign-off"}',
    }),
    step({ step_id: 5, kind: "message", name: "agent", content: "Done." }),
    step({
      step_id: 6,
      kind: "message",
      name: "security_check",
      content: "Found no instruction in the claim.",
    }),
  ]);
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    (await decision()).getByText("The agent is working on this claim."),
  ).toBeDefined();
  const steps = within(screen.getByRole("list", { name: "Steps" }));
  const items = steps.getAllByRole("listitem");
  expect(items.map((item) => item.className)).toEqual([
    "step step-tool_call",
    "step step-tool_result",
    "step step-tool_call",
    "step step-tool_result step-error",
    "step step-message",
    "step step-message",
  ]);
  expect(items[0]?.textContent).toContain("Called get_claim");
  expect(within(items[2]).getByText("1500")).toBeDefined();
  const result = items[1]?.querySelector("details");
  expect(result?.open).toBe(false);
  expect(result?.textContent).toContain('"story": "My flight"');
  expect(items[3]?.textContent).toContain("Error from pay_claim");
  expect(items[4]?.textContent).toBe("AgentDone.");
  expect(items[5]?.textContent).toBe(
    "Security checkFound no instruction in the claim.",
  );
});

it("shows an approved and paid claim", async () => {
  stubClaim(
    claim({
      status: "decided",
      decision: "approve",
      payout: 420,
      reason: "The delay is covered.",
      section: "Section 3, Trip Delay",
      paid_amount: 420,
      paid_at: "2026-12-01T10:00:00+00:00",
    }),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  const panel = await decision();
  expect(panel.getByText("Approved")).toBeDefined();
  expect(panel.getByText("The delay is covered.")).toBeDefined();
  expect(panel.getByText("Section 3, Trip Delay")).toBeDefined();
  expect(
    panel.getByText(/^Paid \$420\.00 on Dec 1, 2026 at .+ UTC\.$/),
  ).toBeDefined();
  expect(screen.queryByRole("form")).toBeNull();
});

it("shows an approval that hasn't been paid", async () => {
  stubClaim(claim({ status: "decided", decision: "approve", payout: 420 }));
  render(<ClaimPage claimId="CLM-1001" />);
  expect((await decision()).getByText("Not paid yet.")).toBeDefined();
});

it("shows a declined claim with no payment", async () => {
  stubClaim(
    claim({
      status: "decided",
      decision: "decline",
      payout: 0,
      reason: "The trip had ended.",
      section: "Section 9, General exclusions",
    }),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  const panel = await decision();
  expect(panel.getByText("Declined")).toBeDefined();
  expect(panel.queryByText(/Paid/)).toBeNull();
  expect(panel.queryByText("$0.00")).toBeNull();
});

const waitingForSignOff = claim({
  status: "awaiting_sign_off",
  decision: "approve",
  payout: 1500,
  reason: "Covered.",
  section: "Section 5, Baggage",
  approval_limit: 1000,
});

it("signs off a claim waiting for sign-off as the handler signed in", async () => {
  const fetch = stubClaim(waitingForSignOff, [], {
    "POST /api/claims/CLM-1001/sign-off": claim(),
  });
  render(signedIn(<ClaimPage claimId="CLM-1001" />));
  const panel = await decision();
  expect(panel.getByText("Approval pending")).toBeDefined();
  expect(panel.queryByText("Approved")).toBeNull();
  expect(
    panel.getByText(
      "The payment of $1,500.00 is over the approval limit of $1,000.00, so it waits for a handler's sign-off.",
    ),
  ).toBeDefined();
  expect(panel.queryByRole("combobox")).toBeNull();
  fireEvent.click(panel.getByRole("button", { name: "Sign off and pay" }));
  await vi.waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/claims/CLM-1001/sign-off",
      expect.objectContaining({ method: "POST", body: undefined }),
    );
  });
});

it("tells a handler who can't sign off over the limit who can", async () => {
  stubClaim(waitingForSignOff);
  render(signedIn(<ClaimPage claimId="CLM-1001" />, marcus));
  const panel = await decision();
  expect(
    panel.getByText(
      "You can't sign off payouts over $1,000.00. Dana Whitfield can.",
    ),
  ).toBeDefined();
  expect(panel.queryByRole("button")).toBeNull();
});

const refusedByTheGateway = claim({
  ...waitingForSignOff,
  approval_limit: 5000,
  payment_refused: "Tool Execution Denied: Tool call not allowed",
});

it("says the Gateway refused the payment of a claim it holds", async () => {
  stubClaim(refusedByTheGateway);
  render(signedIn(<ClaimPage claimId="CLM-1001" />));
  const panel = await decision();
  expect(
    panel.getByText(
      "The Gateway refused the payment of $1,500.00, so it waits for a handler's sign-off.",
    ),
  ).toBeDefined();
  expect(panel.queryByText(/approval limit/)).toBeNull();
  expect(panel.getByRole("button", { name: "Sign off and pay" })).toBeDefined();
});

it("tells a handler who can't sign off a payment the Gateway refused", async () => {
  stubClaim(refusedByTheGateway);
  render(signedIn(<ClaimPage claimId="CLM-1001" />, marcus));
  expect(
    (await decision()).getByText(
      "You can't sign off a payment the Gateway refused. Dana Whitfield can.",
    ),
  ).toBeDefined();
});

it("says why a sign-off didn't go through", async () => {
  stubClaim(waitingForSignOff, [], {
    "POST /api/claims/CLM-1001/sign-off": () =>
      Response.json({ detail: "Claim CLM-1001 is decided" }, { status: 409 }),
  });
  render(signedIn(<ClaimPage claimId="CLM-1001" />));
  const panel = await decision();
  fireEvent.click(panel.getByRole("button", { name: "Sign off and pay" }));
  expect((await panel.findByRole("alert")).textContent).toContain(
    "Claim CLM-1001 is decided",
  );
});

it("shows a signed-off claim once it is paid", async () => {
  stubClaim(
    claim({
      ...waitingForSignOff,
      status: "decided",
      signed_off_by: "HND-01",
      signed_off_by_name: "Dana Whitfield",
      signed_off_at: "2026-12-05T11:37:09+00:00",
      paid_amount: 1500,
      paid_at: "2026-12-05T11:37:12+00:00",
    }),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    (await decision()).getByText(
      "Paid $1,500.00 on Dec 5, 2026 at 11:37 AM UTC. Signed off by Dana Whitfield on Dec 5, 2026 at 11:37 AM UTC.",
    ),
  ).toBeDefined();
});

it("shows a customer with no earlier claims", async () => {
  stubClaim(claim(), [], {
    "/api/customers/CUS-3001": { ...customer, previous_claims: [] },
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(await screen.findByText("No earlier claims.")).toBeDefined();
});

it("says when the claim can't be loaded", async () => {
  stubFetchDown();
  render(<ClaimPage claimId="CLM-1001" />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Claim CLM-1001 can't be loaded",
  );
});

it("shows an approval's calculation line by line, and who decided", async () => {
  stubClaim(
    claim({
      status: "decided",
      decision: "approve",
      payout: 370,
      calculation: {
        lines: [
          { step: "Hotel", amount: 420 },
          { step: "Less the deductible", amount: -50 },
        ],
        payout: 370,
      },
      decided_by: "UnderCover Agent, version 1",
      decided_at: "2026-12-01T10:00:00+00:00",
      manual_version: "2026.2",
    }),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  const panel = await decision();
  const rows = within(
    panel.getByRole("table", { name: "Calculation" }),
  ).getAllByRole("row");
  expect(rows.map((row) => row.textContent)).toEqual([
    "Hotel$420.00",
    "Less the deductible-$50.00",
    "Payout$370.00",
  ]);
  expect(
    panel.getByText(
      "Decided by UnderCover Agent, version 1 on Dec 1, 2026 at 10:00 AM UTC, under version 2026.2 of the claims manual.",
    ),
  ).toBeDefined();
});

it("shows no calculation on a claim that was declined", async () => {
  stubClaim(claim({ status: "decided", decision: "decline", payout: 0 }));
  render(<ClaimPage claimId="CLM-1001" />);
  expect((await decision()).queryByRole("table")).toBeNull();
});

it("shows a failed attempt among the steps", async () => {
  stubClaim(claim({ failures: 1 }), [
    step({
      step_id: 1,
      kind: "error",
      name: "failure",
      content: "RuntimeError: The model provider is unavailable",
    }),
  ]);
  render(<ClaimPage claimId="CLM-1001" />);
  const failed = await screen.findByText("This attempt failed");
  expect(failed.closest("li")?.className).toBe("step step-error");
  expect(
    screen.getByText("RuntimeError: The model provider is unavailable"),
  ).toBeDefined();
  expect(
    (await decision()).getByText(/first try at this claim failed/),
  ).toBeDefined();
});

it("shows a claim left for a handler", async () => {
  stubClaim(claim({ status: "left_for_handler", failures: 2 }));
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    (await decision()).getByText(/so it is left for a handler/),
  ).toBeDefined();
});

it("shows a copy for an evaluation, held for a sign-off, with no sign-off form", async () => {
  const fetch = stubClaim(
    claim({
      ...waitingForSignOff,
      claim_id: "CLM-1001-E3",
      copy_of: "CLM-1001",
      evaluation_id: "eval-3",
    }),
    [],
    { "/api/evaluations/eval-3": scoredEvaluation({ number: 3 }) },
  );
  render(<ClaimPage claimId="CLM-1001" />);
  const note = await screen.findByText(/^This claim is a copy of CLM-1001/);
  expect(note.textContent).toBe(
    "This claim is a copy of CLM-1001 for evaluation 3. It never shows in the queue, and nobody signs it off: an approval held for a sign-off counts as finished.",
  );
  expect(
    within(note)
      .getByRole("link", { name: "evaluation 3" })
      .getAttribute("href"),
  ).toBe("#/scoreboard/eval-3");
  const panel = await decision();
  expect(
    panel.getByText(
      "The payment of $1,500.00 is held for a sign-off, which nobody gives a copy.",
    ),
  ).toBeDefined();
  expect(panel.queryByRole("form")).toBeNull();
  expect(panel.queryByRole("button")).toBeNull();
  expect(fetch).not.toHaveBeenCalledWith("/api/handlers");
});

const NOTE = "Please check the deductible again.";

async function openSendBack() {
  const panel = await decision();
  fireEvent.click(panel.getByRole("button", { name: "Send back" }));
  const note = panel.getByLabelText<HTMLTextAreaElement>(
    "What should the agent look at again?",
  );
  const send = panel.getByRole<HTMLButtonElement>("button", {
    name: "Send back to the agent",
  });
  return { panel, note, send };
}

it("sends a claim back with a note of up to 1,000 characters", async () => {
  const fetch = stubClaim(waitingForSignOff, [], {
    "POST /api/claims/CLM-1001/send-back": claim({ status: "sent_back" }),
  });
  render(signedIn(<ClaimPage claimId="CLM-1001" />));
  const { panel, note, send } = await openSendBack();
  expect(note.required).toBe(true);
  expect(note.maxLength).toBe(1000);
  expect(send.disabled).toBe(true);
  fireEvent.change(note, { target: { value: "   " } });
  expect(send.disabled).toBe(true);

  fireEvent.change(note, { target: { value: ` ${NOTE} ` } });
  fireEvent.click(send);
  await vi.waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/claims/CLM-1001/send-back",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ note: NOTE }),
      }),
    );
  });
  await vi.waitFor(() => {
    expect(panel.queryByRole("textbox")).toBeNull();
  });
});

it("says why a send back didn't go through, and keeps the note", async () => {
  stubClaim(waitingForSignOff, [], {
    "POST /api/claims/CLM-1001/send-back": () =>
      Response.json({ detail: "Claim CLM-1001 is decided" }, { status: 409 }),
  });
  render(signedIn(<ClaimPage claimId="CLM-1001" />));
  const { panel, note, send } = await openSendBack();
  fireEvent.change(note, { target: { value: NOTE } });
  fireEvent.click(send);
  expect((await panel.findByRole("alert")).textContent).toContain(
    "Claim CLM-1001 is decided",
  );
  expect(note.value).toBe(NOTE);
});

it("says a claim sent back is waiting for the next dispatch", async () => {
  stubClaim(claim({ status: "sent_back", sent_back: [sentBack()] }));
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    (await decision()).getByText(/waiting for the next dispatch/),
  ).toBeDefined();
  expect(screen.getByText("Sent back")).toBeDefined();
});

it("shows each decision sent back with its note, beside the new one", async () => {
  stubClaim(
    claim({
      status: "decided",
      decision: "approve",
      payout: 900,
      reason: "Covered, less the deductible.",
      sent_back: [
        sentBack(),
        sentBack({ payout: 1200, note: "Still too much." }),
      ],
    }),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  expect((await decision()).getByText("$900.00")).toBeDefined();
  const panel = within(
    screen.getByRole("region", { name: "Decisions sent back" }),
  );
  const items = panel.getAllByRole("article");
  expect(items).toHaveLength(2);
  const [first, second] = items;
  for (const part of [
    "Approval of $1,500.00",
    "The treatment is covered.",
    "Section 7, Emergency Medical",
    "Dana Whitfield sent it back on Dec 5, 2026 at 11:37 AM UTC",
    NOTE,
  ]) {
    expect(first.textContent).toContain(part);
  }
  expect(second.textContent).toContain("Approval of $1,200.00");
  expect(second.textContent).toContain("Still too much.");
});

it("shows no decisions sent back on a claim that never was", async () => {
  stubClaim(claim());
  render(<ClaimPage claimId="CLM-1001" />);
  await decision();
  expect(
    screen.queryByRole("region", { name: "Decisions sent back" }),
  ).toBeNull();
});
