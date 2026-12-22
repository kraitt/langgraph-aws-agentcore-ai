import { afterEach, expect, it, vi } from "vitest";
import { listClaims, startRound } from "./api";
import { stubFetch } from "./testing";

const BACKEND = "https://abc.lambda-url.eu-west-2.on.aws";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it("calls the backend at the dashboard's own address", async () => {
  stubFetch({ "/api/claims": [] });
  expect(await listClaims()).toEqual([]);
});

it("calls the backend at the address the dashboard was built with", async () => {
  vi.stubEnv("VITE_UNDERCOVER_API", BACKEND);
  stubFetch({ [`${BACKEND}/api/claims`]: [] });
  expect(await listClaims()).toEqual([]);
});

it("sends a handler's changes to that address too", async () => {
  vi.stubEnv("VITE_UNDERCOVER_API", BACKEND);
  stubFetch({ [`POST ${BACKEND}/api/rounds`]: { round_id: "round-1" } });
  expect(await startRound()).toEqual({ round_id: "round-1" });
});
