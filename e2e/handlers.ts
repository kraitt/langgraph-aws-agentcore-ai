// The handlers the end-to-end tests sign in as, against the stand-in for our Cognito
// user pool in e2e/cognito.mjs, and where the setup step saves Dana's session.
export const COGNITO_PORT = 8004;
export const COGNITO = {
  COGNITO_USER_POOL_ID: "eu-west-2_EndToEnd1",
  COGNITO_CLIENT_ID: "e2e-app-client",
  COGNITO_ENDPOINT: `http://127.0.0.1:${String(COGNITO_PORT)}`,
};
export const PASSWORD = "e2e-handler-password";
export const DANA = "dana.whitfield@undercover.com";
export const MARCUS = "marcus.oyelaran@undercover.com";
export const DANA_SESSION = "e2e/.auth/dana.json";

// The agent's app client, which e2e/api.ts signs in as to call the backend as the agent.
export const AGENT = {
  UNDERCOVER_AGENT_CLIENT_ID: "e2e-agents-app-client",
  AGENT_SECRET: "e2e-agents-secret",
};

// Where the end-to-end backend listens, which the stand-in for the Copilot calls.
export const BACKEND_URL = "http://127.0.0.1:8100";
