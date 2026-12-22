import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Improvement } from "./Improvement";
import {
  dialogOf,
  posts,
  refusal,
  regionOf,
  routes,
  VERSIONS,
  WAITING,
} from "./improvementTesting";
import {
  evaluation,
  marcus,
  round,
  signedIn,
  stubFetch,
  stubFetchDown,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  [round({ stage: "First evaluations, 2 of 3" }), "First evaluations, 2 of 3"],
  [round({ stage: "The improver is working" }), "The improver is working"],
  [WAITING, "A change is waiting for approval"],
  [
    round({ version_tried: 2, stage: "Evaluations of version 2, 1 of 3" }),
    "Evaluations of version 2, 1 of 3",
  ],
  [
    round({ version_tried: 2, verdict: "kept", why: "accuracy improved" }),
    "Kept: accuracy improved",
  ],
  [
    round({
      status: "waiting",
      verdict: "kept",
      proposal: { tool: "propose_recipe", args: { reason: "Shorter." } },
    }),
    "A new recipe is waiting for approval",
  ],
])("shows where an open round has got to: %#", async (open, current) => {
  stubFetch(routes([open]));
  render(signedIn(<Improvement />));
  const panel = await regionOf("Round 1");
  expect(panel.getByText("Open").className).toContain("tone-marigold");
  const steps = panel.getByRole("list", { name: "Where the round has got to" });
  const at = within(steps)
    .getAllByRole("listitem")
    .find((step) => step.getAttribute("aria-current") === "step");
  expect(at?.textContent).toBe(current);
  expect(within(steps).getAllByRole("listitem")).toHaveLength(6);
});

it.each([
  [
    round({
      status: "finished",
      version_tried: 3,
      verdict: "kept",
      why: "accuracy improved",
    }),
    "Finished. Version 3 was kept: accuracy improved.",
  ],
  [round({ status: "finished" }), "Finished. The improver proposed no change."],
  [
    round({ status: "stopped", stopped_by: "HND-01" }),
    "Stopped by Dana Whitfield.",
  ],
  [
    round({
      status: "stopped",
      stopped_because: "The agent stopped answering",
    }),
    "Stopped: The agent stopped answering.",
  ],
  [
    round({
      status: "stopped",
      stopped_because: "The agent on AgentCore Runtime is out of reach.",
    }),
    "Stopped: The agent on AgentCore Runtime is out of reach.",
  ],
])("says how a closed round ended: %#", async (closed, ended) => {
  stubFetch(routes([closed]));
  render(signedIn(<Improvement />));
  const panel = await regionOf("Round 1");
  expect(panel.getByText(ended)).toBeDefined();
  expect(
    panel.queryByRole("list", { name: "Where the round has got to" }),
  ).toBeNull();
});

it("shows the round's facts and only its own evaluations", async () => {
  stubFetch(
    routes([round({ version_tried: 3 })], {
      "/api/evaluations": [
        evaluation({ number: 7, run_id: "eval-7", round_id: "round-1" }),
        evaluation({ number: 6, run_id: "eval-6", round_id: null }),
        evaluation({
          number: 5,
          run_id: "eval-5",
          round_id: "round-1",
          eval_set: "evaluation",
          tiny: false,
          claim_count: 50,
          status: "running",
        }),
      ],
    }),
  );
  render(signedIn(<Improvement />));
  const panel = await regionOf("Round 1");
  expect(
    panel.getByText("Dana Whitfield, Dec 7, 2026 at 10:00 AM UTC"),
  ).toBeDefined();
  expect(panel.getByText("Recipe 1")).toBeDefined();
  expect(
    panel.getByRole("link", { name: "Version 3" }).getAttribute("href"),
  ).toBe("#/configuration");
  expect(panel.getByText("$0.1234 of $0.50")).toBeDefined();
  const table = within(panel.getByRole("table"));
  const rows = table.getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent)).toEqual([
    "Evaluation 51Evaluation set, 50 claimsWorking60%",
    "Evaluation 71Held-out set, 5 tiny claimsFinished60%",
  ]);
  expect(
    table.getByRole("link", { name: "Evaluation 7" }).getAttribute("href"),
  ).toBe("#/scoreboard/eval-7");
});

it("shows a change waiting with its reason, models and diff", async () => {
  stubFetch(
    routes([WAITING], {
      "/api/configuration/versions": VERSIONS,
    }),
  );
  render(signedIn(<Improvement />));
  const panel = await regionOf("A change is waiting for approval");
  expect(panel.getByText("Most mistakes missed the section.")).toBeDefined();
  expect(panel.getByText("Claude Opus 4.6, low effort")).toBeDefined();
  expect(panel.getByText("Amazon Ergo 1.0, its default effort")).toBeDefined();
  expect(panel.getByText("+1").className).toBe("added-count");
  expect(panel.getByText("−0").className).toBe("muted");
  const diff = panel.getByRole("list", { name: "The instructions' changes" });
  expect(within(diff).getByText("Read the section first.")).toBeDefined();
  expect(within(diff).getByText("Added:")).toBeDefined();
});

it("says when a proposal's text was changed in Amazon Bedrock", async () => {
  stubFetch(
    routes([round({ ...WAITING, proposal_diff: [], draft_changed: true })]),
  );
  render(<Improvement />);
  const panel = await regionOf("A change is waiting for approval");
  expect(panel.getByRole("alert").textContent).toContain("can't be approved");
  expect(panel.queryByText("No lines changed.")).toBeNull();
});

it("shows a recipe waiting with no model, and says when nothing changed", async () => {
  stubFetch(
    routes([
      round({
        status: "waiting",
        proposal: { tool: "propose_recipe", args: { reason: "Shorter." } },
      }),
    ]),
  );
  render(signedIn(<Improvement />));
  const panel = await regionOf("A new recipe is waiting for approval");
  expect(panel.getByText("Shorter.")).toBeDefined();
  expect(panel.queryByText("Model before")).toBeNull();
  expect(panel.getByText("No lines changed.")).toBeDefined();
  fireEvent.click(panel.getByRole("button", { name: "Approve" }));
  expect(
    (await dialogOf("Approve the recipe?")).getByText(
      "The new recipe becomes the current recipe, which the next round follows.",
    ),
  ).toBeDefined();
});

it("approves a proposal once it's confirmed in our dialog", async () => {
  const fetch = stubFetch(
    routes([WAITING], { "POST /api/rounds/round-1/approval": WAITING }),
  );
  render(signedIn(<Improvement />));
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = await dialogOf("Approve the change?");
  fireEvent.click(dialog.getByRole("button", { name: "Approve the change" }));
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  expect(posts(fetch).map(([path]) => path)).toEqual([
    "/api/rounds/round-1/approval",
  ]);
});

it("shows a refusal's message in the dialog", async () => {
  stubFetch(
    routes([WAITING], {
      "POST /api/rounds/round-1/approval": refusal(
        "A dispatch is already running. Try again once it finishes.",
      ),
    }),
  );
  render(signedIn(<Improvement />));
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = await dialogOf("Approve the change?");
  fireEvent.click(dialog.getByRole("button", { name: "Approve the change" }));
  expect((await dialog.findByRole("alert")).textContent).toContain(
    "A dispatch is already running. Try again once it finishes.",
  );
});

it("needs a reason to reject, and sends it", async () => {
  const fetch = stubFetch(
    routes([WAITING], { "POST /api/rounds/round-1/rejection": WAITING }),
  );
  render(signedIn(<Improvement />));
  const reject = await screen.findByRole("button", { name: "Reject" });
  expect(reject.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(reject);
  expect(reject.getAttribute("aria-expanded")).toBe("true");
  const send = screen.getByRole("button", { name: "Reject the change" });
  expect((send as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Why reject it?"), {
    target: { value: "Keep the instructions short." },
  });
  expect((send as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(send);
  await waitFor(() => {
    expect(screen.queryByLabelText("Why reject it?")).toBeNull();
  });
  const [post] = posts(fetch);
  expect(post[0]).toBe("/api/rounds/round-1/rejection");
  expect(post[1]?.body).toBe('{"reason":"Keep the instructions short."}');
});

it("shows a rejection's refusal beside the form", async () => {
  stubFetch(
    routes([WAITING], {
      "POST /api/rounds/round-1/rejection": refusal("Round 1 is stopped"),
    }),
  );
  render(signedIn(<Improvement />));
  fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
  fireEvent.change(screen.getByLabelText("Why reject it?"), {
    target: { value: "No." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Reject the change" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Round 1 is stopped",
  );
  expect(screen.getByLabelText("Why reject it?")).toBeDefined();
});

it("starts a round from the page header, showing a refusal", async () => {
  const finished = round({ status: "finished" });
  const fetch = stubFetch(
    routes([finished], { "POST /api/rounds": { round_id: "round-2" } }),
  );
  render(signedIn(<Improvement />));
  fireEvent.click(await screen.findByRole("button", { name: "Start a round" }));
  await waitFor(() => {
    expect(posts(fetch).map(([path]) => path)).toEqual(["/api/rounds"]);
  });
  expect(screen.queryByRole("dialog")).toBeNull();
  cleanup();

  stubFetch(
    routes([finished], {
      "POST /api/rounds": refusal("A dispatch is already running."),
    }),
  );
  render(signedIn(<Improvement />));
  fireEvent.click(await screen.findByRole("button", { name: "Start a round" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "A dispatch is already running.",
  );
});

it("asks before it stops a round", async () => {
  const fetch = stubFetch(
    routes([round()], { "POST /api/rounds/round-1/stop": round() }),
  );
  render(signedIn(<Improvement />));
  const stop = await screen.findByRole("button", { name: "Stop the round" });
  expect(screen.queryByRole("button", { name: "Start a round" })).toBeNull();
  fireEvent.click(stop);
  fireEvent.click(
    (await dialogOf("Stop round 1?")).getByRole("button", { name: "Cancel" }),
  );
  expect(posts(fetch)).toHaveLength(0);
  fireEvent.click(stop);
  fireEvent.click(
    (await dialogOf("Stop round 1?")).getByRole("button", {
      name: "Stop the round",
    }),
  );
  await waitFor(() => {
    expect(posts(fetch).map(([path]) => path)).toEqual([
      "/api/rounds/round-1/stop",
    ]);
  });
});

it("asks outside the page's header, which cuts off what's in it", async () => {
  stubFetch(routes([round()]));
  render(signedIn(<Improvement />));
  fireEvent.click(
    await screen.findByRole("button", { name: "Stop the round" }),
  );
  const dialog = await screen.findByRole("dialog", { name: "Stop round 1?" });
  expect(dialog.closest("header")).toBeNull();
});

it("tells Marcus what he can't do in place of every button", async () => {
  stubFetch(routes([WAITING]));
  const { container } = render(signedIn(<Improvement />, marcus));
  await screen.findByRole("list", { name: "The instructions' changes" });
  expect(
    [...container.querySelectorAll(".not-allowed")].map(
      (note) => note.textContent,
    ),
  ).toEqual([
    "Only a handler who can sign off payouts over $1,000.00 can stop a round. Marcus Oyelaran can't.",
    "Only a handler who can sign off payouts over $1,000.00 can approve or reject the improver's proposals. Marcus Oyelaran can't.",
  ]);
  for (const name of ["Approve", "Reject", "Stop the round", "Start a round"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  cleanup();
  stubFetch(routes([]));
  render(signedIn(<Improvement />, marcus));
  expect((await screen.findByText(/can start a round/)).textContent).toContain(
    "Marcus Oyelaran can't.",
  );
});

it("says what to do before any round has run", async () => {
  stubFetch(routes([]));
  render(signedIn(<Improvement />));
  expect(
    (await regionOf("Versions tried")).getByText(
      "No version tried yet. Start a round to try one.",
    ),
  ).toBeDefined();
  expect(
    (await regionOf("Rounds")).getByText(/^No rounds yet\./),
  ).toBeDefined();
  expect(screen.queryByRole("region", { name: /^Round \d/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Start a round" })).toBeDefined();
});

it("says when the rounds can't be loaded", async () => {
  stubFetchDown();
  render(signedIn(<Improvement />));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "The rounds",
  );
});
