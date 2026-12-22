import type { APIRequestContext } from "@playwright/test";
import { test as base } from "@playwright/test";
import { AGENT, COGNITO, DANA, PASSWORD } from "./handlers";
import type { Payload } from "./stand-in";
import { standIn } from "./stand-in";

interface Callers {
  /** The backend's API as the agent calls it, signed in as itself. */
  agent: APIRequestContext;
  /** The backend's API as Dana Whitfield calls it, signed in. */
  dana: APIRequestContext;
  /** What a stand-in for the agent has been asked to work, which it always takes. Any
   * run or round of it that's still going after the test is stopped. */
  asked: Payload[];
}

/** The headers of a request from a handler, signed in as the dashboard signs them in. */
export async function signedIn(request: APIRequestContext, email: string) {
  const response = await request.post(COGNITO.COGNITO_ENDPOINT, {
    headers: {
      "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
    },
    data: {
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD },
      ClientId: COGNITO.COGNITO_CLIENT_ID,
    },
  });
  const { AuthenticationResult } = (await response.json()) as {
    AuthenticationResult: { AccessToken: string };
  };
  return { Authorization: `Bearer ${AuthenticationResult.AccessToken}` };
}

/** The headers of a request from the agent, signed in as it signs itself in. */
async function signedInAsAgent(request: APIRequestContext) {
  const client = `${AGENT.UNDERCOVER_AGENT_CLIENT_ID}:${AGENT.AGENT_SECRET}`;
  const response = await request.post(
    `${COGNITO.COGNITO_ENDPOINT}/oauth2/token`,
    {
      headers: {
        Authorization: `Basic ${Buffer.from(client).toString("base64")}`,
      },
      form: { grant_type: "client_credentials", scope: "undercover/agent" },
    },
  );
  const { access_token } = (await response.json()) as { access_token: string };
  return { Authorization: `Bearer ${access_token}` };
}

export const test = base.extend<Callers>({
  agent: async ({ playwright, baseURL, request }, provide) => {
    const agent = await playwright.request.newContext({
      baseURL,
      extraHTTPHeaders: await signedInAsAgent(request),
    });
    await provide(agent);
    await agent.dispose();
  },
  dana: async ({ playwright, baseURL, request }, provide) => {
    const dana = await playwright.request.newContext({
      baseURL,
      extraHTTPHeaders: await signedIn(request, DANA),
    });
    await provide(dana);
    await dana.dispose();
  },
  asked: async ({ agent }, provide) => {
    const { asked, close } = await standIn({ accepted: true });
    await provide(asked);
    const data = { reason: "The end-to-end test is over" };
    for (const { run_id, round_id } of asked) {
      if (run_id) await agent.post(`/api/runs/${run_id}/stop`, { data });
      if (round_id)
        await agent.post(`/api/improver/rounds/${round_id}/failure`, { data });
    }
    await close();
  },
});

/** Record a decision on a claim, with a calculation that comes to an approval's payout. */
export async function recordDecision(
  agent: APIRequestContext,
  claimId: string,
  decision: string,
  payout = 0,
) {
  const path = `/api/claims/${claimId}`;
  if (decision === "approve") {
    const alone = await calculate(agent, claimId, payout);
    await calculate(agent, claimId, payout + (payout - alone));
  }
  return agent.post(`${path}/decision`, {
    data: {
      decision,
      payout,
      reason: "Decided as the end-to-end test says.",
      section: "Section 7, Emergency Medical",
      decided_by: "UnderCover Agent, version 1",
    },
  });
}

/** What an amount of medical costs on a claim pays, less its plan's deductible. */
async function calculate(
  agent: APIRequestContext,
  claimId: string,
  amount: number,
) {
  const line = { description: "Covered costs", amount, kind: "expense" };
  const worked = await agent.post(`/api/claims/${claimId}/payout`, {
    data: {
      benefit: "emergency_medical",
      lines: [{ ...line, quantity: 1, nights: 0, hours: 0 }],
      paid_by_others: 0,
    },
  });
  return ((await worked.json()) as { payout: number }).payout;
}
