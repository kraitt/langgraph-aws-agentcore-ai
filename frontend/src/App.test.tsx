import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { accessToken, signIn, signOut } from "./auth";
import {
  claimSummary,
  dana,
  dataPage,
  dataTable,
  marcus,
  models,
  scoredEvaluation,
  settings,
  stubFetch,
  version,
} from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.mocked(accessToken).mockResolvedValue("test-token");
  window.location.hash = "";
});

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

const current = (name: string) =>
  screen.getByRole("link", { name }).getAttribute("aria-current");

function signedOut() {
  vi.mocked(accessToken).mockResolvedValue(undefined);
}

async function signInAs(email: string) {
  fireEvent.change(await screen.findByLabelText("Email"), {
    target: { value: email },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "secret" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

it("has a header with links to the queue, the scoreboard, improvement, the configuration, the settings and the data", async () => {
  stubFetch({ "/api/me": dana, "/api/claims": [] });
  render(<App />);
  expect(screen.getByText("UnderCover")).toBeDefined();
  const nav = await screen.findByRole("navigation");
  expect(
    [...nav.querySelectorAll("a")].map((link) => [
      link.getAttribute("href"),
      link.textContent,
    ]),
  ).toEqual([
    ["#/", "Claims queue"],
    ["#/scoreboard", "Evaluations"],
    ["#/improvement", "Improvement"],
    ["#/configuration", "Configuration"],
    ["#/settings", "Settings"],
    ["#/data", "Data"],
  ]);
});

it("follows the hash to a table on the Data page", async () => {
  stubFetch({
    "/api/me": dana,
    "/api/claims": [],
    "/api/data": [dataTable("claims", ["claim_id"])],
    "/api/data/claims?after=": dataPage({
      table: dataTable("claims", ["claim_id"]),
      items: [{ claim_id: "CLM-1001" }],
    }),
  });
  render(<App />);
  go("#/data/claims");
  expect(
    await screen.findByRole("heading", { name: "Data", level: 1 }),
  ).toBeDefined();
  expect(current("Data")).toBe("page");
  expect(
    await screen.findByRole("list", { name: "Items in claims" }),
  ).toBeDefined();
});

it("shows the queue first", async () => {
  stubFetch({ "/api/me": dana, "/api/claims": [claimSummary()] });
  render(<App />);
  expect(
    await screen.findByRole("heading", {
      name: "Travel Insurance Claims Queue",
    }),
  ).toBeDefined();
  expect(current("Claims queue")).toBe("page");
});

it("takes the handler back to the queue from the Claims queue in the header", async () => {
  stubFetch({
    "/api/me": dana,
    "/api/claims": [],
    "/api/settings": settings(),
  });
  window.location.hash = "#/settings";
  render(<App />);
  const desk = await screen.findByRole("link", { name: "Claims queue" });
  expect(desk.getAttribute("href")).toBe("#/");
  go(desk.getAttribute("href") ?? "");
  expect(
    await screen.findByRole("heading", {
      name: "Travel Insurance Claims Queue",
    }),
  ).toBeDefined();
  expect(current("Claims queue")).toBe("page");
});

it("follows the hash to a claim, the configuration and the settings", async () => {
  stubFetch({
    "/api/me": dana,
    "/api/claims": [],
    "/api/configuration/versions": [version()],
    "/api/models": models,
    "/api/documents/policy_wording/sections": [],
    "/api/documents/claims_manual/sections": [],
    "/api/settings": settings(),
    "/api/handlers": [dana, marcus],
    "/api/configuration/current": version(),
  });
  render(<App />);
  go("#/claims/CLM-1001");
  expect(
    await screen.findByRole("heading", { name: /CLM-1001/ }),
  ).toBeDefined();
  expect(current("Claims queue")).toBe("page");
  go("#/configuration");
  expect(
    await screen.findByRole("heading", { name: "Configuration" }),
  ).toBeDefined();
  expect(current("Configuration")).toBe("page");
  go("#/settings");
  expect(
    await screen.findByRole("heading", { name: "Settings", level: 1 }),
  ).toBeDefined();
  expect(current("Settings")).toBe("page");
});

it("opens the configuration from an old link to the instructions", async () => {
  stubFetch({
    "/api/me": dana,
    "/api/configuration/versions": [version()],
    "/api/models": models,
  });
  window.location.hash = "#/instructions";
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Configuration" }),
  ).toBeDefined();
  expect(current("Configuration")).toBe("page");
});

it("follows the hash to the scoreboard and to an evaluation", async () => {
  stubFetch({
    "/api/me": dana,
    "/api/claims": [],
    "/api/evaluations": [],
    "/api/evaluations/eval-1": scoredEvaluation(),
  });
  render(<App />);
  go("#/scoreboard");
  expect(
    await screen.findByRole("heading", { name: "Evaluations" }),
  ).toBeDefined();
  expect(current("Evaluations")).toBe("page");
  expect(current("Claims queue")).toBeNull();
  go("#/scoreboard/eval-1");
  expect(
    await screen.findByRole("heading", { name: "Evaluation 1" }),
  ).toBeDefined();
  expect(current("Evaluations")).toBe("page");
});

it.each([
  "#/",
  "#/claims/CLM-1001",
  "#/scoreboard",
  "#/configuration",
  "#/settings",
])(
  "with no session, %s shows the sign-in form and nothing else",
  async (hash) => {
    signedOut();
    const fetch = stubFetch({});
    window.location.hash = hash;
    render(<App />);
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeDefined();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  },
);

it("says when the email and password don't match a handler", async () => {
  signedOut();
  stubFetch({});
  vi.mocked(signIn).mockRejectedValueOnce(
    new Error("That email and password don't match a handler."),
  );
  render(<App />);
  await signInAs("dana.whitfield@undercover.com");
  expect((await screen.findByRole("alert")).textContent).toBe(
    "That email and password don't match a handler.",
  );
});

it("signs out someone the backend doesn't know as a handler", async () => {
  signedOut();
  stubFetch({
    "/api/me": () =>
      Response.json(
        { detail: "Sign in as a handler to do this." },
        { status: 401 },
      ),
  });
  render(<App />);
  await signInAs("someone@example.com");
  expect((await screen.findByRole("alert")).textContent).toBe(
    "That email and password don't match a handler.",
  );
  expect(signOut).toHaveBeenCalled();
});

it("signs in, shows the handler in the header, and signs out", async () => {
  signedOut();
  stubFetch({ "/api/me": marcus, "/api/claims": [] });
  render(<App />);
  await signInAs("marcus.oyelaran@undercover.com");
  expect(signIn).toHaveBeenCalledWith(
    "marcus.oyelaran@undercover.com",
    "secret",
  );
  const header = screen.getByRole("banner");
  expect(await within(header).findByText("Marcus Oyelaran")).toBeDefined();
  expect(screen.getByText("Claims Handler")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("form", { name: "Sign in" })).toBeDefined();
  expect(screen.queryByText("Marcus Oyelaran")).toBeNull();
});

it("sends the session's token with every request", async () => {
  const fetch = stubFetch({ "/api/me": dana, "/api/claims": [] });
  render(<App />);
  await screen.findByRole("heading", { name: "Travel Insurance Claims Queue" });
  expect(fetch.mock.calls.length).toBeGreaterThan(1);
  for (const [, init] of fetch.mock.calls) {
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer test-token",
    );
  }
});
