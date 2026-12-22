import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Scoreboard } from "./Scoreboard";
import { evaluation, marcus, signedIn, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const RESET = "Reset evaluation";
const PATH = "/api/evaluations/reset";

async function ask() {
  await screen.findByRole("link", { name: "Evaluation 1" });
  fireEvent.click(screen.getByRole("button", { name: RESET }));
  return within(screen.getByRole("dialog", { name: "Reset the evaluations?" }));
}

it("isn't there for a handler who can't sign off over the limit", async () => {
  stubFetch({ "/api/evaluations": [evaluation()] });
  render(signedIn(<Scoreboard />, marcus));
  await screen.findByRole("link", { name: "Evaluation 1" });
  expect(screen.queryByRole("button", { name: RESET })).toBeNull();
});

it("asks first, and Cancel sends nothing", async () => {
  const fetch = stubFetch({ "/api/evaluations": [evaluation()] });
  render(signedIn(<Scoreboard />));
  const dialog = await ask();
  expect(dialog.getByText(/can't be undone/)).toBeDefined();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetch).not.toHaveBeenCalledWith(PATH, expect.anything());
});

it("deletes the evaluations, then shows there are none", async () => {
  let listed = [evaluation()];
  stubFetch({
    "/api/evaluations": () => Response.json(listed),
    [`POST ${PATH}`]: () => {
      listed = [];
      return Response.json({ deleted: 1 });
    },
  });
  render(signedIn(<Scoreboard />));
  const dialog = await ask();
  fireEvent.click(dialog.getByRole("button", { name: RESET }));
  expect(await screen.findByText(/No evaluations yet/)).toBeDefined();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows the refusal while an evaluation is running", async () => {
  const refusal =
    "An evaluation is already running. Try again once it finishes.";
  stubFetch({
    "/api/evaluations": [evaluation()],
    [`POST ${PATH}`]: () => Response.json({ detail: refusal }, { status: 409 }),
  });
  render(signedIn(<Scoreboard />));
  const dialog = await ask();
  fireEvent.click(dialog.getByRole("button", { name: RESET }));
  expect((await dialog.findByRole("alert")).textContent).toBe(refusal);
});
