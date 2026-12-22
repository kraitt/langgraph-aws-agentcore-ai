import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Answer } from "./Answer";
import { Answered, ConfirmationCard } from "./ConfirmationCard";
import type { CopilotStep } from "./conversation";
import { confirmation, copilotStep } from "./copilotTesting";
import { StepCard } from "./StepCard";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function card(fields: Partial<CopilotStep> = {}) {
  render(
    <ol>
      <StepCard step={copilotStep(fields)} />
    </ol>,
  );
  return screen.getByRole("listitem");
}

it("shows a working card with a spinner and the seconds so far", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-12T10:00:03Z"));
  const working = card({ state: "working", output: null, seconds: null });
  expect(working.textContent).toBe("Claims: get_claim CLM-1003Working, 3 s");
  expect(working.querySelector(".spinner")).not.toBeNull();
  act(() => {
    vi.advanceTimersByTime(2000);
  });
  expect(working.textContent).toContain("Working, 5 s");
});

it("shows a done card with the time it took", () => {
  expect(card().textContent).toBe("Claims: get_claim CLM-10031.2 s");
});

it("shows a refused card and a failed one with the reason", () => {
  const reason =
    "You can't sign off payouts over $1,000.00. Dana Whitfield can.";
  const refused = card({
    kind: "action",
    name: "sign_off",
    state: "refused",
    reason,
  });
  expect(refused.textContent).toBe(
    `An action: sign_off CLM-1003Refused${reason}`,
  );
  expect(refused.querySelector(".card-reason")?.textContent).toBe(reason);
  cleanup();
  const failed = card({ state: "failed", reason: "The app timed out" });
  expect(failed.textContent).toContain("FailedThe app timed out");
});

it("opens to what was asked and what came back, with a lookup's files and owners", () => {
  const lookup = card({
    kind: "context",
    name: "lookup_term",
    main_input: "unattended",
    inputs: { term: "unattended" },
    output: '{"term": "Unattended"}',
    sources: [
      {
        file: "glossary.yaml",
        system: "Policy administration",
        owner: "Data governance",
        reviewed: "2026-11-01",
      },
    ],
  });
  const head = screen.getByRole("button", { name: /lookup_term unattended/ });
  expect(head.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(head);
  expect(head.getAttribute("aria-expanded")).toBe("true");
  expect(lookup.textContent).toContain('Asked{\n  "term": "unattended"\n}');
  expect(lookup.textContent).toContain('Came back{\n  "term": "Unattended"\n}');
  expect(screen.getByRole("list", { name: "Sources" }).textContent).toBe(
    "glossary.yaml, owned by Data governance",
  );
});

it("sets an action's card apart from the lookups", () => {
  expect(card({ kind: "action", name: "send_back" }).className).toBe(
    "card card-action card-done",
  );
  cleanup();
  expect(card().className).toBe("card card-claims card-done");
});

it("shows an answer's markdown, with its table and each claim id linked", () => {
  render(
    <Answer
      markdown={
        "Two payouts need you:\n\n| Claim | Payout |\n|---|---|\n| CLM-1003 | $3,750.00 |\n| `CLM-1008` | $1,500.00 |\n\nSee CLM-1003's page. <b>bold</b>"
      }
    />,
  );
  const table = screen.getByRole("table");
  expect(table.querySelectorAll("tbody tr")).toHaveLength(2);
  const links = screen.getAllByRole("link", { name: "CLM-1003" });
  expect(links.map((link) => link.getAttribute("href"))).toEqual([
    "#/claims/CLM-1003",
    "#/claims/CLM-1003",
  ]);
  expect(screen.queryByRole("link", { name: "CLM-1008" })).toBeNull();
  expect(document.querySelector("b")).toBeNull();
});

it("shows the confirmation from our records, and answers it either way", () => {
  const onAnswer = vi.fn();
  render(
    <ConfirmationCard card={confirmation} busy={false} onAnswer={onAnswer} />,
  );
  const shown = screen.getByRole("region", {
    name: "Sign off and pay CLM-1003?",
  });
  expect(shown.textContent).toContain("CustomerDaniel Okafor");
  expect(shown.textContent).toContain("Amount to pay$3,750.00");
  expect(shown.textContent).toContain(confirmation.reason);
  expect(
    screen.getByRole("link", { name: "CLM-1003" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1003");
  fireEvent.click(screen.getByRole("button", { name: "Sign off and pay" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onAnswer.mock.calls).toEqual([["sign_off"], ["cancel"]]);
});

it("holds both buttons while an answer is on its way, and shows a refusal", () => {
  render(
    <ConfirmationCard
      card={confirmation}
      busy
      error="Answer the confirmation first"
      onAnswer={vi.fn()}
    />,
  );
  for (const button of screen.getAllByRole("button")) {
    expect(button).toHaveProperty("disabled", true);
  }
  expect(screen.getByRole("alert").textContent).toBe(
    "Answer the confirmation first",
  );
});

it("says what the handler chose once a confirmation is answered", () => {
  render(<Answered card={confirmation} answer="cancel" />);
  expect(document.body.textContent).toBe(
    "You chose Cancel for CLM-1003, $3,750.00.",
  );
});
