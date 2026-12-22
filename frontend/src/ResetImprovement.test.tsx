import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Improvement } from "./Improvement";
import { dialogOf, KEPT, posts, refusal, routes } from "./improvementTesting";
import { marcus, round, signedIn, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const RESET = "Reset improvement";
const PATH = "/api/improvement/reset";

async function ask() {
  fireEvent.click(await screen.findByRole("button", { name: RESET }));
  return dialogOf("Reset improvement?");
}

it.each([
  ["Start a round", KEPT],
  ["Stop the round", round()],
])("sits beside %s", async (action, latest) => {
  stubFetch(routes([latest]));
  render(signedIn(<Improvement />));
  const beside = (await screen.findByRole("button", { name: RESET }))
    .parentElement;
  expect(beside?.textContent).toBe(`${action}${RESET}`);
});

it("isn't there for a handler who can't sign off over the limit", async () => {
  stubFetch(routes([KEPT]));
  render(signedIn(<Improvement />, marcus));
  await screen.findByText(/can start a round/);
  expect(screen.queryByRole("button", { name: RESET })).toBeNull();
});

it("says what goes and what stays, and Cancel sends nothing", async () => {
  const fetch = stubFetch(routes([KEPT]));
  render(signedIn(<Improvement />));
  const dialog = await ask();
  expect(dialog.getByText(/can't be undone/)).toBeTruthy();
  expect(dialog.getByText(/claims queue.+stay/)).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(posts(fetch)).toHaveLength(0);
});

it("resets improvement, then shows it with no rounds", async () => {
  const rounds = [KEPT];
  const fetch = stubFetch({
    ...routes([]),
    "/api/rounds": () => Response.json(rounds),
    [`POST ${PATH}`]: () => {
      rounds.pop();
      return Response.json({ version: 1 });
    },
  });
  render(signedIn(<Improvement />));
  const dialog = await ask();
  fireEvent.click(dialog.getByRole("button", { name: RESET }));
  expect(await screen.findByText(/No rounds yet/)).toBeTruthy();
  expect(posts(fetch).map(([path]) => path)).toEqual([PATH]);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows the refusal while the improver is working", async () => {
  const why =
    "The improver is working on round 1. Try again once it pauses or finishes.";
  stubFetch(routes([round()], { [`POST ${PATH}`]: refusal(why) }));
  render(signedIn(<Improvement />));
  const dialog = await ask();
  fireEvent.click(dialog.getByRole("button", { name: RESET }));
  expect((await dialog.findByRole("alert")).textContent).toBe(why);
});
