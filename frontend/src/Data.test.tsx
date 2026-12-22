import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Data } from "./Data";
import { dataPage, dataTable, stubFetch, stubFetchDown } from "./testing";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const TABLES = [
  dataTable("claims", ["claim_id"]),
  dataTable("handlers", ["handler_id"]),
  dataTable("steps", ["claim_id", "step_id"]),
];

const DANA = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  data: { email: "dana.whitfield@undercover.com" },
};
const MARCUS = { handler_id: "HND-02", name: "Marcus Oyelaran" };

const claims = (ids: string[], next: string | null) =>
  dataPage({
    table: TABLES[0],
    items: ids.map((claim_id) => ({ claim_id, status: "waiting" })),
    next,
  });

/** Render the page and let its first requests answer. */
async function shown(table?: string) {
  vi.useFakeTimers();
  render(<Data table={table} />);
  await act(() => vi.advanceTimersByTimeAsync(0));
}

const items = (table: string) =>
  within(screen.getByRole("list", { name: `Items in ${table}` })).getAllByRole(
    "listitem",
  );

it("lists every table, and asks to choose one", async () => {
  stubFetch({ "/api/data": TABLES });
  await shown();
  const tables = within(screen.getByRole("navigation", { name: "Tables" }));
  expect(
    tables
      .getAllByRole("link")
      .map((link) => [link.textContent, link.getAttribute("href")]),
  ).toEqual([
    ["claims", "#/data/claims"],
    ["handlers", "#/data/handlers"],
    ["steps", "#/data/steps"],
  ]);
  expect(screen.getByText("Choose a table to see its items.")).toBeDefined();
});

it("lists the tables in alphabetical order, whatever order they come in", async () => {
  stubFetch({
    "/api/data": [
      dataTable("schema_version", ["id"]),
      dataTable("models", ["model"]),
      dataTable("claims", ["claim_id"]),
      dataTable("model_calls", ["claim_id", "call_id"]),
    ],
  });
  await shown();
  const tables = within(screen.getByRole("navigation", { name: "Tables" }));
  expect(tables.getAllByRole("link").map((link) => link.textContent)).toEqual([
    "claims",
    "model_calls",
    "models",
    "schema_version",
  ]);
});

it("marks the table shown", async () => {
  stubFetch({
    "/api/data": TABLES,
    "/api/data/handlers?after=": dataPage({ items: [DANA] }),
  });
  await shown("handlers");
  const tables = within(screen.getByRole("navigation", { name: "Tables" }));
  expect(
    tables.getByRole("link", { name: "handlers" }).getAttribute("aria-current"),
  ).toBe("page");
  expect(
    tables.getByRole("link", { name: "claims" }).getAttribute("aria-current"),
  ).toBeNull();
});

it("shows a table's items by their keys, each opening to its whole record", async () => {
  stubFetch({
    "/api/data": TABLES,
    "/api/data/handlers?after=": dataPage({ items: [DANA, MARCUS] }),
  });
  await shown("handlers");
  const [first, second] = items("handlers");
  const key = within(first).getByText("HND-01", { selector: "summary code" });
  expect(first.querySelector("summary")?.textContent).toContain(
    "name Dana Whitfield",
  );
  expect(second.textContent).toContain("HND-02");
  const details = first.querySelector("details");
  expect(details?.open).toBe(false);
  fireEvent.click(key);
  expect(details?.open).toBe(true);
  expect(
    within(first).getByText("email", { selector: "dt" }).nextElementSibling
      ?.textContent,
  ).toBe("dana.whitfield@undercover.com");
});

it("joins the keys of a table with two", async () => {
  stubFetch({
    "/api/data": TABLES,
    "/api/data/steps?after=": dataPage({
      table: TABLES[2],
      items: [{ claim_id: "CLM-1001", step_id: 3, kind: "message" }],
    }),
  });
  await shown("steps");
  expect(within(items("steps")[0]).getByText("CLM-1001 · 3")).toBeDefined();
});

it("pages forward and back", async () => {
  const fetch = stubFetch({
    "/api/data": TABLES,
    "/api/data/claims?after=": claims(["CLM-1001", "CLM-1002"], "m1"),
    "/api/data/claims?after=m1": claims(["CLM-1003"], null),
  });
  await shown("claims");
  const previous = () =>
    screen.getByRole<HTMLButtonElement>("button", { name: "Previous page" });
  const next = () =>
    screen.getByRole<HTMLButtonElement>("button", { name: "Next page" });
  expect(screen.getByText("Page 1")).toBeDefined();
  expect(previous().disabled).toBe(true);
  expect(next().disabled).toBe(false);

  fireEvent.click(next());
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("Page 2")).toBeDefined();
  expect(items("claims").map((item) => item.textContent)).toEqual([
    expect.stringContaining("CLM-1003"),
  ]);
  expect(next().disabled).toBe(true);
  expect(previous().disabled).toBe(false);

  fetch.mockClear();
  fireEvent.click(previous());
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("Page 1")).toBeDefined();
  expect(fetch).toHaveBeenCalledWith(
    "/api/data/claims?after=",
    expect.anything(),
  );
});

it("says when a table has no items", async () => {
  stubFetch({ "/api/data": TABLES, "/api/data/handlers?after=": dataPage() });
  await shown("handlers");
  expect(screen.getByText("This table has no items.")).toBeDefined();
});

it("says when a later page has no more items", async () => {
  stubFetch({
    "/api/data": TABLES,
    "/api/data/claims?after=": claims(["CLM-1001"], "m1"),
    "/api/data/claims?after=m1": claims([], null),
  });
  await shown("claims");
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("No more items.")).toBeDefined();
  expect(
    screen.getByRole<HTMLButtonElement>("button", { name: "Next page" })
      .disabled,
  ).toBe(true);
});

it("reads the page again on Refresh, and never on its own", async () => {
  const fetch = stubFetch({
    "/api/data": TABLES,
    "/api/data/claims?after=": claims(["CLM-1001"], null),
  });
  await shown("claims");
  const reads = () =>
    fetch.mock.calls.filter(([path]) => path === "/api/data/claims?after=")
      .length;
  expect(reads()).toBe(1);
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(fetch).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(reads()).toBe(2);
});

it("shows the backend's refusal", async () => {
  stubFetch({
    "/api/data": TABLES,
    "/api/data/nothing?after=": () =>
      Response.json({ detail: "Table nothing not found" }, { status: 404 }),
  });
  await shown("nothing");
  expect(screen.getByRole("alert").textContent).toBe("Table nothing not found");
});

it("says to press Refresh when the backend can't be reached", async () => {
  stubFetchDown();
  await shown("claims");
  expect(screen.getByRole("heading", { name: "Data", level: 1 })).toBeDefined();
  expect(screen.getAllByRole("alert")[0].textContent).toContain(
    "press Refresh",
  );
});

it("says to press Refresh when the dev server answers for a backend that's down", async () => {
  stubFetch({
    "/api/data": () => new Response("", { status: 502 }),
    "/api/data/claims?after=": () => new Response("", { status: 502 }),
  });
  await shown("claims");
  expect(screen.getAllByRole("alert")[0].textContent).toContain(
    "press Refresh",
  );
});

it("keeps the tables, and starts at page 1, when another table is chosen", async () => {
  const fetch = stubFetch({
    "/api/data": TABLES,
    "/api/data/claims?after=": claims(["CLM-1001"], "m1"),
    "/api/data/claims?after=m1": claims(["CLM-1002"], null),
    "/api/data/handlers?after=": dataPage({ items: [DANA] }),
  });
  vi.useFakeTimers();
  const { rerender } = render(<Data table="claims" />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  const link = screen.getByRole("link", { name: "handlers" });
  rerender(<Data table="handlers" />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByRole("link", { name: "handlers" })).toBe(link);
  expect(
    fetch.mock.calls.filter(([path]) => path === "/api/data"),
  ).toHaveLength(1);
  expect(screen.getByText("Page 1")).toBeDefined();
  expect(items("handlers")).toHaveLength(1);
});
