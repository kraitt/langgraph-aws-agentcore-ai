import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { APPEARANCE_KEY } from "./appearance";
import { Settings } from "./Settings";
import {
  dana,
  marcus,
  models,
  settings,
  signedIn,
  stubFetch,
  stubFetchDown,
  version,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  delete document.documentElement.dataset.appearance;
});

const CHANGED = "2026-12-07T10:15:00+00:00";

function routes(extra: Record<string, unknown> = {}) {
  return {
    "/api/settings": settings({
      changes: {
        ...settings().changes,
        round_spending_limit: {
          changed_by: "H-01",
          changed_by_name: "Dana Whitfield",
          changed_at: CHANGED,
        },
      },
    }),
    "/api/models": models,
    "/api/configuration/current": version(),
    "/api/handlers": [dana, marcus],
    ...extra,
  };
}

const group = (name: string) => screen.getByRole("group", { name });

it("shows each setting with who changed it and when, and the models allowed", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />));
  expect(
    await screen.findByRole("heading", { name: "Settings", level: 1 }),
  ).toBeDefined();
  expect(screen.getByText(/What the claim agent may pay/)).toBeDefined();
  await screen.findByRole("form", { name: "The settings" });

  expect(
    within(group("Spending limit for a round")).getByText(
      "Changed by Dana Whitfield on Dec 7, 2026 at 10:15 AM UTC",
    ),
  ).toBeDefined();
  expect(
    within(group("Approval limit")).getByText(
      /^From the seed data, Dec 1, 2026/,
    ),
  ).toBeDefined();
  expect(screen.getByLabelText(/^Approval limit/)).toHaveProperty(
    "value",
    "1000",
  );
  expect(screen.getByLabelText(/^Objective: accuracy/)).toHaveProperty(
    "value",
    "60",
  );
  expect(screen.getByLabelText(/^Tolerance: cost per claim/)).toHaveProperty(
    "value",
    "100",
  );

  const table = within(
    screen.getByRole("region", { name: "The models the claim agent may use" }),
  );
  expect(
    table.getAllByRole("columnheader").map((header) => header.textContent),
  ).toEqual([
    "Model",
    "Reasoning efforts",
    "Input price per million tokens",
    "Output price per million tokens",
  ]);
  const rows = table.getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent)).toEqual([
    "Claude Opus 4.6anthropic.claude-opus-4-6-v1low effort, medium effort$5.50$27.50",
    "Amazon Ergo 1.0global.amazon.ergo-1.0its default effort$1.00$3.00",
  ]);
});

it("lists the changes in our dialog and saves them once confirmed", async () => {
  const fetch = stubFetch(routes({ "PUT /api/settings": settings() }));
  render(signedIn(<Settings />));
  const limit = await screen.findByLabelText(/^Spending limit for a round/);
  fireEvent.change(limit, { target: { value: "0.75" } });
  fireEvent.change(screen.getByLabelText(/^Noise: accuracy/), {
    target: { value: "12" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  const dialog = within(
    await screen.findByRole("dialog", { name: "Save these changes?" }),
  );
  expect(
    dialog.getAllByRole("listitem").map((item) => item.textContent),
  ).toEqual([
    "Noise: accuracy: 10 points to 12 points",
    "Spending limit for a round: $0.50 to $0.75",
  ]);
  fireEvent.click(dialog.getByRole("button", { name: "Save changes" }));

  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
  const body = JSON.parse(put?.[1]?.body as string) as Record<string, unknown>;
  expect(body).toEqual({
    ...settings(),
    changes: undefined,
    judge: undefined,
    noise: { ...settings().noise, accuracy: 0.12 },
    round_spending_limit: 0.75,
  });
  expect(screen.getByRole("status").textContent).toBe("Saved.");
});

it("sends nothing when the dialog is cancelled, or when nothing changed", async () => {
  const fetch = stubFetch(routes());
  render(signedIn(<Settings />));
  const limit = await screen.findByLabelText(/^Spending limit for a round/);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(screen.getByRole("status").textContent).toBe(
    "Nothing has changed yet.",
  );
  expect(screen.queryByRole("dialog")).toBeNull();

  fireEvent.change(limit, { target: { value: "0.75" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await screen.findByRole("dialog");
  fireEvent.keyDown(window, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
});

it("shows the backend's reason when it refuses the changes", async () => {
  stubFetch(
    routes({
      "PUT /api/settings": () =>
        Response.json(
          {
            detail: [
              {
                loc: ["body", "round_spending_limit"],
                msg: "Input should be greater than or equal to 0",
              },
            ],
          },
          { status: 422 },
        ),
    }),
  );
  render(signedIn(<Settings />));
  fireEvent.change(
    await screen.findByLabelText(/^Spending limit for a round/),
    { target: { value: "0.75" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: "Save changes" }));
  expect((await dialog.findByRole("alert")).textContent).toBe(
    "round_spending_limit: Input should be greater than or equal to 0",
  );
});

it("shows a handler who can't change the settings their values, and why", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />, marcus));
  expect(
    await screen.findByText(
      "Only a handler who can sign off payouts over the limit can change the settings. Dana Whitfield can.",
    ),
  ).toBeDefined();
  expect(screen.queryByRole("form")).toBeNull();
  expect(screen.queryByRole("spinbutton")).toBeNull();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  const limit = within(
    screen.getByRole("region", { name: "Spending limit for a round" }),
  );
  expect(limit.getByText("$0.50")).toBeDefined();
  expect(
    limit.getByText("Changed by Dana Whitfield on Dec 7, 2026 at 10:15 AM UTC"),
  ).toBeDefined();
  const noise = within(screen.getByRole("region", { name: "Noise" }));
  expect(noise.getByText("10 points")).toBeDefined();
  expect(noise.getAllByText("15%")).toHaveLength(2);
  expect(
    within(screen.getByRole("region", { name: "Objectives" })).getByText(
      "1.00",
    ),
  ).toBeDefined();
});

it("is light until a handler chooses otherwise, and remembers the choice in this browser", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />));
  const appearance = within(
    await screen.findByRole("region", { name: "Appearance" }),
  );
  expect(appearance.getByLabelText("Light")).toHaveProperty("checked", true);
  expect(document.documentElement.dataset.appearance).toBeUndefined();

  fireEvent.click(appearance.getByLabelText("Dark"));
  expect(document.documentElement.dataset.appearance).toBe("dark");
  expect(localStorage.getItem(APPEARANCE_KEY)).toBe("dark");

  cleanup();
  render(signedIn(<Settings />));
  const again = within(
    await screen.findByRole("region", { name: "Appearance" }),
  );
  expect(again.getByLabelText("Dark")).toHaveProperty("checked", true);

  fireEvent.click(again.getByLabelText("Same as the computer"));
  expect(document.documentElement.dataset.appearance).toBe("system");
  expect(localStorage.getItem(APPEARANCE_KEY)).toBe("system");

  fireEvent.click(again.getByLabelText("Light"));
  expect(document.documentElement.dataset.appearance).toBeUndefined();
  expect(localStorage.getItem(APPEARANCE_KEY)).toBeNull();
});

it("says when the settings can't be loaded", async () => {
  stubFetchDown();
  render(signedIn(<Settings />));
  expect((await screen.findByRole("alert")).textContent).toMatch(
    /^The settings can't be loaded/,
  );
});

it("says it's loading before the settings come", () => {
  stubFetch(routes());
  render(signedIn(<Settings />));
  expect(screen.getByRole("status").textContent).toBe("Loading the settings…");
});

const modelPanel = async () =>
  within(
    await screen.findByRole("region", { name: "The claim agent's model" }),
  );

it("offers each model at each of its efforts, with the current one chosen", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />));
  const panel = await modelPanel();
  const select = panel.getByLabelText("Model and reasoning effort");
  expect(
    within(select)
      .getAllByRole("option")
      .map((option) => option.textContent),
  ).toEqual([
    "Claude Opus 4.6, low effort",
    "Claude Opus 4.6, medium effort",
    "Amazon Ergo 1.0, its default effort",
  ]);
  expect(
    within(select).getByRole("option", { selected: true }).textContent,
  ).toBe("Claude Opus 4.6, low effort");
  expect(
    panel.getByText("Current: version 1, Claude Opus 4.6, low effort"),
  ).toBeDefined();
  expect(
    panel.getByRole("button", { name: "Change the model" }),
  ).toHaveProperty("disabled", true);
});

it("changes the model once confirmed, and then shows the new version", async () => {
  let current = version();
  const ergo = {
    model: "global.amazon.ergo-1.0",
    reasoning_effort: "default",
  } as const;
  const fetch = stubFetch(
    routes({
      "/api/configuration/current": () => Response.json(current),
      "PUT /api/configuration/model": () => {
        current = version({ version: 2, ...ergo });
        return Response.json(current);
      },
    }),
  );
  render(signedIn(<Settings />));
  const panel = await modelPanel();
  const select = panel.getByLabelText("Model and reasoning effort");
  const option = panel.getByRole<HTMLOptionElement>("option", {
    name: "Amazon Ergo 1.0, its default effort",
  });
  fireEvent.change(select, { target: { value: option.value } });
  fireEvent.click(panel.getByRole("button", { name: "Change the model" }));

  const dialog = within(
    await screen.findByRole("dialog", {
      name: "Change the claim agent's model?",
    }),
  );
  expect(
    dialog.getByText(
      "From Claude Opus 4.6, low effort to Amazon Ergo 1.0, its default effort.",
    ),
  ).toBeDefined();
  expect(dialog.getByText(/without an evaluation first/)).toBeDefined();
  expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
  fireEvent.click(dialog.getByRole("button", { name: "Change the model" }));

  expect(
    await screen.findByText(
      "Current: version 2, Amazon Ergo 1.0, its default effort",
    ),
  ).toBeDefined();
  expect(screen.queryByRole("dialog")).toBeNull();
  const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(put?.[1]?.body as string)).toEqual(ergo);
});

it("says why when the backend refuses to change the model", async () => {
  const detail =
    "Round 1 is still open. Finish or stop it, then choose the model.";
  stubFetch(
    routes({
      "PUT /api/configuration/model": () =>
        Response.json({ detail }, { status: 409 }),
    }),
  );
  render(signedIn(<Settings />));
  const panel = await modelPanel();
  const option = panel.getByRole<HTMLOptionElement>("option", {
    name: "Claude Opus 4.6, medium effort",
  });
  fireEvent.change(panel.getByLabelText("Model and reasoning effort"), {
    target: { value: option.value },
  });
  fireEvent.click(panel.getByRole("button", { name: "Change the model" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: "Change the model" }));
  expect((await dialog.findByRole("alert")).textContent).toBe(detail);
});

it("shows a model that's no longer allowed by its id, so it can be changed", async () => {
  stubFetch(
    routes({ "/api/configuration/current": version({ model: "old-model" }) }),
  );
  render(signedIn(<Settings />));
  const panel = await modelPanel();
  expect(panel.getByRole("option", { selected: true }).textContent).toBe(
    "old-model, low effort",
  );
});

it("shows a handler who can't change the settings the model alone", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />, marcus));
  const panel = await modelPanel();
  expect(
    panel.getByText("Current: version 1, Claude Opus 4.6, low effort"),
  ).toBeDefined();
  expect(panel.queryByRole("combobox")).toBeNull();
  expect(panel.queryByRole("button")).toBeNull();
});

const judgePanel = async () =>
  within(await screen.findByRole("region", { name: "The judge's model" }));

const OPUS_LOW = {
  model: "anthropic.claude-opus-4-6-v1",
  reasoning_effort: "low",
} as const;

function pick(panel: Awaited<ReturnType<typeof judgePanel>>, name: string) {
  const option = panel.getByRole<HTMLOptionElement>("option", { name });
  fireEvent.change(panel.getByLabelText("Model and reasoning effort"), {
    target: { value: option.value },
  });
}

it("shows the judge, which nobody has changed yet, and warns about slow ones", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />));
  const panel = await judgePanel();
  expect(
    panel.getByText("Current: Amazon Ergo 1.0, its default effort"),
  ).toBeDefined();
  expect(panel.getByText("Never changed.")).toBeDefined();
  expect(panel.getByText(/60 seconds .* not graded/)).toBeDefined();
  expect(
    panel.getByRole("button", { name: "Change the judge" }),
  ).toHaveProperty("disabled", true);
});

it("changes the judge once confirmed, and keeps what's typed in the settings", async () => {
  let current = settings();
  const fetch = stubFetch(
    routes({
      "/api/settings": () => Response.json(current),
      "PUT /api/settings/judge": () => {
        const judge = {
          changed_by: "HND-01",
          changed_by_name: "Dana Whitfield",
          changed_at: CHANGED,
        };
        current = settings({
          judge: OPUS_LOW,
          changes: { ...settings().changes, judge },
        });
        return Response.json(current);
      },
    }),
  );
  render(signedIn(<Settings />));
  const limit = await screen.findByLabelText(/^Spending limit for a round/);
  fireEvent.change(limit, { target: { value: "0.75" } });
  const panel = await judgePanel();
  pick(panel, "Claude Opus 4.6, low effort");
  fireEvent.click(panel.getByRole("button", { name: "Change the judge" }));

  const dialog = within(
    await screen.findByRole("dialog", { name: "Change the judge's model?" }),
  );
  expect(
    dialog.getByText(
      "From Amazon Ergo 1.0, its default effort to Claude Opus 4.6, low effort.",
    ),
  ).toBeDefined();
  expect(dialog.getByText(/evaluate the current version again/)).toBeDefined();
  fireEvent.click(dialog.getByRole("button", { name: "Change the judge" }));

  expect(
    await screen.findByText("Current: Claude Opus 4.6, low effort"),
  ).toBeDefined();
  expect(
    panel.getByText("Changed by Dana Whitfield on Dec 7, 2026 at 10:15 AM UTC"),
  ).toBeDefined();
  expect(screen.queryByRole("dialog")).toBeNull();
  const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
  expect(JSON.parse(put?.[1]?.body as string)).toEqual(OPUS_LOW);
  expect(screen.getByLabelText(/^Spending limit for a round/)).toHaveProperty(
    "value",
    "0.75",
  );
});

it("shows a handler who can't change the settings the judge alone", async () => {
  stubFetch(routes());
  render(signedIn(<Settings />, marcus));
  const panel = await judgePanel();
  expect(
    panel.getByText("Current: Amazon Ergo 1.0, its default effort"),
  ).toBeDefined();
  expect(panel.queryByRole("combobox")).toBeNull();
  expect(panel.queryByRole("button")).toBeNull();
});
