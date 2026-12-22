// @vitest-environment node
import { dirname } from "node:path";
import { resolveConfig } from "vite";
import { expect, it, vi } from "vitest";

const FRONTEND = dirname(import.meta.dirname);

// Vite gives the page only the settings whose names vite.config.ts lets through. The
// other tests stub import.meta.env itself, so they can't see one that's held back.
it("gives the page its sign-in settings, and no other of Cognito's", async () => {
  const settings = {
    COGNITO_USER_POOL_ID: "__USER_POOL_ID__",
    COGNITO_CLIENT_ID: "__CLIENT_ID__",
    COGNITO_ENDPOINT: "http://127.0.0.1:8004",
  };
  for (const [name, value] of Object.entries(settings)) vi.stubEnv(name, value);
  vi.stubEnv("COGNITO_CLIENT_SECRET", "never-in-the-page");
  const { env } = await resolveConfig({ root: FRONTEND, mode: "aws" }, "build");
  expect(env).toMatchObject(settings);
  expect(env).not.toHaveProperty("COGNITO_CLIENT_SECRET");
});
