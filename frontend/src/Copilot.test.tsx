import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Conversation } from "./conversation";
import { OPEN_KEY, SUGGESTIONS, conversationKey } from "./conversation";
import { Copilot } from "./Copilot";
import { confirmation, conversation, started, turn } from "./copilotTesting";
import { dana, stubFetch } from "./testing";

const LIST = "/api/conversations";
const CONVERSATION = "/api/conversations/conv-1";

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Dana's sidebar with conv-1 open, as the backend has it now. */
function openOn(now: () => Conversation, routes: Record<string, unknown> = {}) {
  localStorage.setItem(conversationKey(dana.handler_id), "conv-1");
  const fetch = stubFetch({
    [LIST]: [conversation()],
    [CONVERSATION]: () => Response.json(now()),
    ...routes,
  });
  render(<Copilot me={dana} />);
  return fetch;
}

const box = () => screen.getByRole("textbox", { name: "Ask the Copilot" });

/** The JSON bodies posted to a path. */
const posted = (fetch: ReturnType<typeof stubFetch>, path: string) =>
  fetch.mock.calls
    .filter(([url, init]) => url === path && init?.method === "POST")
    .map(([, init]) => JSON.parse(init?.body as string) as unknown);

const gets = (fetch: ReturnType<typeof stubFetch>) =>
  fetch.mock.calls.filter(
    ([url, init]) => url === CONVERSATION && !init?.method,
  ).length;

it("opens the first time, and remembers being collapsed", async () => {
  stubFetch({ [LIST]: [] });
  render(<Copilot me={dana} />);
  const sidebar = screen.getByRole("complementary", { name: "Copilot" });
  expect(await within(sidebar).findByText("Hello, Dana")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Collapse the Copilot" }));
  expect(localStorage.getItem(OPEN_KEY)).toBe("false");
  expect(screen.queryByText("Hello, Dana")).toBeNull();

  cleanup();
  render(<Copilot me={dana} />);
  const tab = screen.getByRole("button", { name: "Open the Copilot" });
  fireEvent.click(tab);
  expect(localStorage.getItem(OPEN_KEY)).toBe("true");
  expect(await screen.findByText("Hello, Dana")).toBeDefined();
});

it("greets the handler by first name, and asks a suggested question", async () => {
  const fetch = stubFetch({
    [LIST]: [],
    [`POST ${LIST}`]: started,
    [CONVERSATION]: conversation({ turns: [turn({ status: "working" })] }),
  });
  render(<Copilot me={dana} />);
  const suggested = await screen.findByRole("list", {
    name: "Suggested questions",
  });
  expect(
    within(suggested)
      .getAllByRole("button")
      .map((button) => button.textContent),
  ).toEqual(SUGGESTIONS);
  fireEvent.click(screen.getByRole("button", { name: SUGGESTIONS[0] }));
  await screen.findByText("What is CLM-1003?");
  expect(posted(fetch, LIST)).toEqual([{ message: SUGGESTIONS[0] }]);
  expect(localStorage.getItem(conversationKey(dana.handler_id))).toBe("conv-1");
  expect(fetch.mock.calls.at(-1)?.[0]).toBe(CONVERSATION);
});

it("lists a new conversation once, when the list already came back with it", async () => {
  stubFetch({
    [LIST]: [conversation()],
    [`POST ${LIST}`]: started,
    [CONVERSATION]: conversation(),
  });
  render(<Copilot me={dana} />);
  fireEvent.click(await screen.findByRole("button", { name: SUGGESTIONS[0] }));
  await screen.findByText("2 model calls · $0.0012 · 4.5 s");
  fireEvent.click(
    screen.getByRole("button", { name: /Earlier conversations/ }),
  );
  const earlier = screen.getByRole("navigation", {
    name: "Earlier conversations",
  });
  expect(
    within(earlier).getAllByRole("button", { name: /CLM-1003/ }),
  ).toHaveLength(1);
});

it("shows each turn: the message, its cards, the answer and its small print", async () => {
  openOn(() => conversation());
  const turnShown = (await screen.findByText("What is CLM-1003?")).closest(
    "li",
  );
  expect(turnShown?.querySelector(".said")?.textContent).toBe(
    "What is CLM-1003?",
  );
  expect(screen.getByRole("list", { name: "Steps" }).textContent).toContain(
    "get_claim CLM-1003",
  );
  expect(document.querySelector(".answer")?.textContent).toBe(
    "CLM-1003 waits for your sign-off.",
  );
  expect(document.querySelector(".small-print")?.textContent).toBe(
    "2 model calls · $0.0012 · 4.5 s",
  );
  expect(box()).toHaveProperty("disabled", false);
});

it("says why a turn failed, and that a stopped one can carry on", async () => {
  openOn(() =>
    conversation({
      turns: [
        turn({ status: "failed", answer: null, error: "The model timed out" }),
        turn({ turn_id: "turn-2", status: "stopped", answer: null }),
      ],
    }),
  );
  expect(
    await screen.findByText(
      "The Copilot couldn't finish: The model timed out.",
    ),
  ).toBeDefined();
  expect(
    screen.getByText(
      "This turn stopped before it finished. You can carry on with a new message.",
    ),
  ).toBeDefined();
});

it("sends with Enter, and starts a new line with Shift+Enter", async () => {
  const fetch = openOn(() => conversation(), {
    [`POST ${CONVERSATION}/messages`]: started,
  });
  await screen.findByText("What is CLM-1003?");
  fireEvent.change(box(), { target: { value: "And CLM-1008?" } });
  fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
  expect(posted(fetch, `${CONVERSATION}/messages`)).toEqual([]);
  fireEvent.keyDown(box(), { key: "Enter" });
  await waitFor(() => {
    expect(posted(fetch, `${CONVERSATION}/messages`)).toEqual([
      { message: "And CLM-1008?" },
    ]);
  });
  expect(box()).toHaveProperty("value", "");
});

it("keeps a message the app refuses, and shows why", async () => {
  openOn(() => conversation(), {
    [`POST ${CONVERSATION}/messages`]: () =>
      Response.json({ detail: "The Copilot isn't running" }, { status: 503 }),
  });
  await screen.findByText("What is CLM-1003?");
  fireEvent.change(box(), { target: { value: "And CLM-1008?" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "The Copilot isn't running",
  );
  expect(box()).toHaveProperty("value", "And CLM-1008?");
});

it("holds the message box while the Copilot works, with a working indicator", async () => {
  openOn(() =>
    conversation({ turns: [turn({ status: "working", answer: null })] }),
  );
  expect(await screen.findByText("The Copilot is working")).toBeDefined();
  expect(box()).toHaveProperty("disabled", true);
  expect(box().getAttribute("placeholder")).toBe("The Copilot is working…");
});

it("asks for the confirmation first, and sends the answer", async () => {
  const waiting = turn({ status: "waiting", answer: null, card: confirmation });
  const fetch = openOn(() => conversation({ turns: [waiting] }), {
    [`POST ${CONVERSATION}/confirmation`]: started,
  });
  await screen.findByRole("region", { name: "Sign off and pay CLM-1003?" });
  expect(box()).toHaveProperty("disabled", true);
  expect(box().getAttribute("placeholder")).toBe(
    "Answer the confirmation first",
  );
  fireEvent.click(screen.getByRole("button", { name: "Sign off and pay" }));
  await waitFor(() => {
    expect(posted(fetch, `${CONVERSATION}/confirmation`)).toEqual([
      { answer: "sign_off" },
    ]);
  });
});

it("checks each second while a turn works, and not once it's done", async () => {
  let shown = 0;
  const fetch = openOn(() => {
    shown += 1;
    const status = shown < 3 ? "working" : "done";
    return conversation({ turns: [turn({ status })] });
  });
  await screen.findByText("2 model calls · $0.0012 · 4.5 s", undefined, {
    timeout: 3000,
  });
  expect(gets(fetch)).toBe(3);
  await new Promise((done) => setTimeout(done, 1500));
  expect(gets(fetch)).toBe(3);
});

it("never checks an idle conversation again", async () => {
  const fetch = openOn(() => conversation());
  await screen.findByText("What is CLM-1003?");
  await new Promise((done) => setTimeout(done, 1500));
  expect(gets(fetch)).toBe(1);
});

it("lists earlier conversations, opens one, and starts a new one", async () => {
  stubFetch({
    [LIST]: [conversation()],
    [CONVERSATION]: conversation(),
  });
  render(<Copilot me={dana} />);
  await screen.findByText("Hello, Dana");
  fireEvent.click(
    screen.getByRole("button", { name: /Earlier conversations/ }),
  );
  const earlier = screen.getByRole("navigation", {
    name: "Earlier conversations",
  });
  fireEvent.click(within(earlier).getByRole("button", { name: /CLM-1003/ }));
  expect(
    await screen.findByText("2 model calls · $0.0012 · 4.5 s"),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  expect(screen.getByText("Hello, Dana")).toBeDefined();
  expect(localStorage.getItem(conversationKey(dana.handler_id))).toBeNull();
});

it("leaves a remembered conversation that isn't the handler's any more", async () => {
  localStorage.setItem(conversationKey(dana.handler_id), "conv-gone");
  stubFetch({ [LIST]: [] });
  render(<Copilot me={dana} />);
  expect(await screen.findByText("Hello, Dana")).toBeDefined();
});
