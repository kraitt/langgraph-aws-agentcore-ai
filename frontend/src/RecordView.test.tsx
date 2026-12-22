import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RecordPreview, RecordView } from "./RecordView";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Render a record and find a field's value by the field's name. */
function view(item: Record<string, unknown>, keys = ["id"]) {
  render(<RecordView item={item} keys={keys} />);
  return (name: string) => {
    const value = screen.getByText(name, {
      selector: "dt",
    }).nextElementSibling;
    if (!value) throw new Error(`${name} has no value`);
    return value;
  };
}

const preview = (item: Record<string, unknown>) =>
  render(<RecordPreview item={item} keys={["id"]} />).container.textContent;

it("shows each field by its name, the keys first", () => {
  const field = view({ status: "waiting", step_id: 3, id: "CLM-1" }, [
    "id",
    "step_id",
  ]);
  expect(screen.getAllByRole("term").map((name) => name.textContent)).toEqual([
    "id",
    "step_id",
    "status",
  ]);
  expect(field("status").textContent).toBe("waiting");
});

it("tells numbers, true or false, and null from text that looks like them", () => {
  const field = view({
    number: 3,
    flag: false,
    none: null,
    digits: "3",
    word: "null",
    blank: "",
  });
  expect(field("number").textContent).toBe("3");
  expect(field("flag").textContent).toBe("false");
  expect(field("none").textContent).toBe("null");
  expect(field("digits").textContent).toBe('"3"');
  expect(field("word").textContent).toBe('"null"');
  expect(field("blank").textContent).toBe('""');
});

it("folds objects and lists, with a long list closed at first", () => {
  const field = view({
    trip: { destination: "Lisbon" },
    travelers: ["Ana"],
    claims: [1, 2, 3, 4, 5, 6],
    add_ons: [],
  });
  const fold = (name: string) => field(name).querySelector("details");
  expect(fold("trip")?.open).toBe(true);
  expect(field("trip").querySelector("summary")?.textContent).toBe("1 field");
  expect(field("destination").textContent).toBe("Lisbon");
  expect(fold("travelers")?.open).toBe(true);
  expect(fold("claims")?.open).toBe(false);
  expect(field("claims").querySelector("summary")?.textContent).toBe(
    "6 entries",
  );
  expect(fold("add_ons")).toBeNull();
  expect(field("add_ons").textContent).toBe("0 entries");
});

it("opens up JSON stored in a string, and says it's stored as text", () => {
  const field = view({ content: '{"claim_id":"CLM-1001"}' });
  expect(field("content").querySelector("summary")?.textContent).toBe(
    "1 field, stored as text",
  );
  expect(field("claim_id").textContent).toBe("CLM-1001");
});

it("folds long text, and keeps all of it", () => {
  const long = "A long story. ".repeat(100);
  const field = view({ story: long });
  expect(field("story").querySelector("details")?.open).toBe(false);
  expect(field("story").querySelector("summary")?.textContent).toContain(
    "1,400 characters",
  );
  expect(field("story").querySelector(".value-text")?.textContent).toBe(long);
});

it("shows the JSON as it's stored, and goes back to the fields", () => {
  const item = { status: "waiting", id: "CLM-1", content: '{"a":1}' };
  view(item);
  fireEvent.click(screen.getByRole("button", { name: "Show JSON" }));
  expect(document.querySelector("pre")?.textContent).toBe(
    JSON.stringify(item, null, 2),
  );
  expect(screen.queryAllByRole("term")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Show fields" }));
  expect(screen.getAllByRole("term")).not.toHaveLength(0);
});

it("copies the JSON", async () => {
  const writeText = vi.fn(() => Promise.resolve());
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  view({ id: "CLM-1" });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Copy JSON" }));
    await Promise.resolve();
  });
  expect(writeText).toHaveBeenCalledWith('{\n  "id": "CLM-1"\n}');
  expect(screen.getByRole("status").textContent).toBe("Copied");
});

it("says what to do when the browser won't copy", async () => {
  vi.stubGlobal("navigator", {});
  view({ id: "CLM-1" });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Copy JSON" }));
    await Promise.resolve();
  });
  expect(screen.getByRole("alert").textContent).toContain("Press Show JSON");
  expect(screen.queryByRole("status")).toBeNull();
});

it("previews the fields that hold something, without the keys or lists", () => {
  expect(
    preview({
      data: { email: "dana@undercover.com", id: "again" },
      id: "HND-01",
      reason: null,
      note: "",
      items: [1],
      name: "Dana",
    }),
  ).toBe("name Dana email dana@undercover.com ");
});

it("previews at most six fields, and the start of a long one", () => {
  const fields = Object.fromEntries(
    ["a", "b", "c", "d", "e", "f", "g"].map((name) => [name, 1]),
  );
  expect(preview(fields)).toBe("a 1 b 1 c 1 d 1 e 1 f 1 ");
  cleanup();
  expect(preview({ story: "x".repeat(61) })).toBe(`story ${"x".repeat(60)}… `);
});
