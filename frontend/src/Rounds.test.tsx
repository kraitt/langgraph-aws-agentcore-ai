import { cleanup, render, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Improvement } from "./Improvement";
import {
  KEPT,
  regionOf,
  ROLLED_BACK,
  routes,
  VERSIONS,
} from "./improvementTesting";
import { round, signedIn, stubFetch, version } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists the rounds newest first, each with its details beneath", async () => {
  const open = round({
    number: 3,
    round_id: "round-3",
    stage: "First evaluations, 1 of 3",
  });
  const stopped = round({
    number: 0,
    round_id: "round-0",
    status: "stopped",
    stopped_by: "HND-01",
  });
  stubFetch(routes([open, KEPT, ROLLED_BACK, stopped]));
  render(signedIn(<Improvement />));
  const table = (await regionOf("Rounds")).getByRole("table");
  const bodies = table.querySelectorAll("tbody");
  expect(bodies).toHaveLength(4);
  const [opened, kept, rolledBack, ended] = [...bodies].map((body) =>
    within(body).getAllByRole("row"),
  );
  expect(opened[0].textContent).toBe(
    "3OpenFirst evaluations, 1 of 3Recipe 1NoneNoneNoneNone$0.1234 of $0.50",
  );
  expect(kept[0].textContent).toBe(
    "2FinishedRecipe 2Version 364% to 76%1.80 to 2.31Kept accuracy improved$0.4321 of $0.50",
  );
  expect(kept[1].textContent).toBe(
    "The improver's reason: Most mistakes missed the section." +
      "Dana Whitfield rejected the change, Dec 7, 2026 at 10:30 AM UTC: Keep the instructions short." +
      "Dana Whitfield approved the change, Dec 7, 2026 at 10:30 AM UTC",
  );
  expect(rolledBack[0].textContent).toContain("1.80 to Not graded");
  expect(rolledBack[0].textContent).toContain(
    "Rolled back it missed the objectives on accuracy",
  );
  expect(rolledBack).toHaveLength(1);
  expect(ended[0].textContent).toContain("Stopped by Dana Whitfield");
});

it("says why a round was stopped, beside the verdict on its version", async () => {
  const fields = {
    status: "stopped",
    stopped_because: "The agent stopped answering",
  } as const;
  const tried = {
    version_tried: 2,
    verdict: "rolled_back",
    why: "the round was stopped",
  } as const;
  stubFetch(
    routes([
      round({ ...fields, ...tried, number: 2, round_id: "round-2" }),
      round(fields),
    ]),
  );
  render(signedIn(<Improvement />));
  const table = (await regionOf("Rounds")).getByRole("table");
  const [both, alone] = [...table.querySelectorAll("tbody")];
  const why = "Stopped: The agent stopped answering";
  expect(both.textContent).toContain(`Rolled back the round was stopped${why}`);
  expect(alone.textContent).toContain(why);
});

it("charts each version tried against version 1, with a key", async () => {
  stubFetch(routes([KEPT], { "/api/configuration/versions": VERSIONS }));
  render(signedIn(<Improvement />));
  const panel = await regionOf("Versions tried");
  const accuracy = panel.getByRole("img", { name: /^Held-out accuracy/ });
  expect(accuracy.getAttribute("aria-label")).toBe(
    "Held-out accuracy. Version 1 64%, version 2 55%, rolled back, version 3 76%, kept.",
  );
  expect(
    [...accuracy.querySelectorAll("circle")].map((point) => point.classList[1]),
  ).toEqual(["point-rolled_back", "point-kept"]);
  expect(within(accuracy).getByText("4")).toBeDefined();
  expect(within(accuracy).getByText("Version 1")).toBeDefined();
  expect(
    panel
      .getByRole("img", { name: /^Held-out grade/ })
      .getAttribute("aria-label"),
  ).toBe(
    "Held-out grade. Version 1 1.80, version 2 1.20, rolled back, version 3 2.31, kept.",
  );
  const key = within(panel.getByRole("list", { name: "Key" }));
  expect(key.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Kept",
    "Rolled back",
    "Under test",
    "Version 1",
  ]);
});

it("says version 1 isn't scored yet before its held-out runs", async () => {
  stubFetch(
    routes([round()], {
      "/api/configuration/versions": [
        version(),
        version({ version: 2, status: "trying", round_id: "round-1" }),
      ],
    }),
  );
  render(signedIn(<Improvement />));
  const panel = await regionOf("Versions tried");
  expect(
    panel
      .getByRole("img", { name: /^Held-out accuracy/ })
      .getAttribute("aria-label"),
  ).toBe("Held-out accuracy. Version 1 isn't scored yet.");
});

it("lists the recipes newest first, each opening what it changed", async () => {
  stubFetch(routes([KEPT]));
  render(signedIn(<Improvement />));
  const panel = await regionOf("Recipes");
  const rows = within(panel.getByRole("table")).getAllByRole("row");
  expect(rows[1].textContent).toBe(
    "Recipe 2Current+1 −0Shorter rounds.Round 2Dana Whitfield, Dec 7, 2026 at 10:30 AM UTC",
  );
  expect(rows[3].textContent).toContain(
    "Recipe 1The first recipeThe lab's recipeThe claims teamNobody needed to",
  );
  expect(within(rows[1]).getByText("Current").className).toContain(
    "tone-cerulean",
  );
  const diff = panel.getByRole("list", { name: "Recipe 2's changes" });
  expect(within(diff).getByText("2. Fix the worst claim.")).toBeDefined();
  expect(panel.getByText("What recipe 2 changed")).toBeDefined();
  expect(within(rows[4]).getByText("1. Call read_results.")).toBeDefined();
});
