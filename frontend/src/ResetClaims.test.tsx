import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ResetClaims } from "./ResetClaims";
import { StartDispatch } from "./StartDispatch";
import { marcus, signedIn, stubFetch } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function reset() {
  fireEvent.click(screen.getByRole("button", { name: "Reset claims" }));
  return within(screen.getByRole("dialog", { name: "Reset the claims?" }));
}

it("sits beside Start a dispatch for a handler who can sign off over the limit", () => {
  render(signedIn(<StartDispatch />));
  const buttons = screen.getAllByRole("button").map((b) => b.textContent);
  expect(buttons).toEqual(["Start a dispatch", "Reset claims"]);
});

it("isn't there for a handler who can't", () => {
  render(signedIn(<StartDispatch />, marcus));
  expect(screen.queryByRole("button", { name: "Reset claims" })).toBeNull();
});

it("asks first, and Cancel sends nothing", () => {
  const fetch = stubFetch({});
  const onReset = vi.fn();
  render(signedIn(<ResetClaims onReset={onReset} />));
  const dialog = reset();
  expect(dialog.getByText(/can't be undone/)).toBeTruthy();
  expect(dialog.getByText(/^The evaluations stay/)).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
  expect(onReset).not.toHaveBeenCalled();
});

it("resets the claims, then loads the page again", async () => {
  const fetch = stubFetch({ "POST /api/reset": { claims: 26 } });
  const onReset = vi.fn();
  render(signedIn(<ResetClaims onReset={onReset} />));
  fireEvent.click(reset().getByRole("button", { name: "Reset claims" }));
  await vi.waitFor(() => {
    expect(onReset).toHaveBeenCalledOnce();
  });
  expect(fetch).toHaveBeenCalledWith(
    "/api/reset",
    expect.objectContaining({ method: "POST" }),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows the refusal while a dispatch is running", async () => {
  const refusal = "A dispatch is already running. Try again once it finishes.";
  stubFetch({
    "POST /api/reset": () =>
      Response.json({ detail: refusal }, { status: 409 }),
  });
  const onReset = vi.fn();
  render(signedIn(<ResetClaims onReset={onReset} />));
  const dialog = reset();
  fireEvent.click(dialog.getByRole("button", { name: "Reset claims" }));
  expect((await dialog.findByRole("alert")).textContent).toBe(refusal);
  expect(onReset).not.toHaveBeenCalled();
});
