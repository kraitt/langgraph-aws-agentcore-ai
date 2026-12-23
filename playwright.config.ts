import { defineConfig } from "@playwright/test";
import { COPILOT_URL } from "./e2e/copilot-stand-in";
import {
  AGENT,
  BACKEND_URL,
  COGNITO,
  COGNITO_PORT,
  DANA_SESSION,
  PASSWORD,
} from "./e2e/handlers";

// The end-to-end tests run their own servers on freshly seeded records, in moto's
// server, never AWS, so they never touch the dev data and can run
// alongside npm run dev. Our Cognito user pool and the judge are stand-ins too,
// and the dashboard runs in a mode of its own, which reads no .env file.
const DASHBOARD_PORT = 5174;
const JUDGE_PORT = 8005;
const JUDGE_URL = `http://127.0.0.1:${String(JUDGE_PORT)}`;
const PROMPTS_PORT = 8010;
const PROMPTS_URL = `http://127.0.0.1:${String(PROMPTS_PORT)}`;
const MOTO_PORT = 8009;
const MOTO_URL = `http://127.0.0.1:${String(MOTO_PORT)}`;

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  // The app keeps one piece of the agent's work going at a time.
  workers: 1,
  use: { baseURL: `http://localhost:${String(DASHBOARD_PORT)}` },
  projects: [
    { name: "setup", testMatch: "*.setup.ts" },
    {
      name: "e2e",
      dependencies: ["setup"],
      use: { storageState: DANA_SESSION },
    },
  ],
  webServer: [
    {
      command: "node e2e/cognito.mjs",
      url: `${COGNITO.COGNITO_ENDPOINT}/${COGNITO.COGNITO_USER_POOL_ID}/.well-known/jwks.json`,
      env: {
        ...COGNITO,
        ...AGENT,
        COGNITO_PORT: String(COGNITO_PORT),
        HANDLER_PASSWORD: PASSWORD,
      },
      reuseExistingServer: false,
    },
    {
      command: "node e2e/judge.mjs",
      url: `${JUDGE_URL}/health`,
      env: { JUDGE_PORT: String(JUDGE_PORT) },
      reuseExistingServer: false,
    },
    {
      command: `uv run moto_server -H 127.0.0.1 -p ${String(MOTO_PORT)}`,
      url: `${MOTO_URL}/moto-api/data.json`,
      reuseExistingServer: false,
    },
    {
      command: `uv run -m api.tests.prompt_library ${String(PROMPTS_PORT)}`,
      url: `${PROMPTS_URL}/health`,
      reuseExistingServer: false,
    },
    {
      command: `uv run -m api.seed && uv run -m uvicorn api.main:app --port ${new URL(BACKEND_URL).port}`,
      url: `${BACKEND_URL}/api/health`,
      env: {
        DYNAMODB_ENDPOINT: MOTO_URL,
        AWS_ACCESS_KEY_ID: "e2e-key-id",
        AWS_SECRET_ACCESS_KEY: "e2e-secret",
        AWS_REGION: "eu-west-2",
        // boto3 reads its region from this one, not AWS_REGION.
        AWS_DEFAULT_REGION: "eu-west-2",
        ...COGNITO,
        // The judge's stand-in, never Amazon Bedrock.
        AWS_ENDPOINT_URL_BEDROCK_RUNTIME: JUDGE_URL,
        // And the prompts', never Amazon Bedrock's.
        AWS_ENDPOINT_URL_BEDROCK_AGENT: PROMPTS_URL,
        UNDERCOVER_CLAIM_PROMPT: "",
        UNDERCOVER_RECIPE_PROMPT: "",
        // The stand-in in e2e/stand-in.ts listens here, never the dev agent on 8080.
        UNDERCOVER_AGENT: "http://127.0.0.1:8003",
        UNDERCOVER_AGENT_RUNTIME: "",
        // And the stand-in in e2e/copilot-stand-in.ts here, never the dev Copilot on 8081.
        UNDERCOVER_COPILOT: COPILOT_URL,
        UNDERCOVER_COPILOT_RUNTIME: "",
      },
      reuseExistingServer: false,
    },
    {
      command: `npx vite frontend --mode e2e --port ${String(DASHBOARD_PORT)} --strictPort`,
      url: `http://localhost:${String(DASHBOARD_PORT)}`,
      env: { BACKEND_URL, ...COGNITO },
      reuseExistingServer: false,
    },
  ],
});
