import { vi } from "vitest";

// No test reaches Cognito: every request carries a test token.
vi.mock("./auth", () => ({
  WRONG_PASSWORD: "That email and password don't match a handler.",
  signIn: vi.fn(() => Promise.resolve()),
  signOut: vi.fn(() => Promise.resolve()),
  accessToken: vi.fn(() => Promise.resolve("test-token")),
  freshToken: vi.fn(() => Promise.resolve("fresh-token")),
}));
