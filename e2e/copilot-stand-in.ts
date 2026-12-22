import { createServer } from "node:http";
import { BACKEND_URL } from "./handlers";

// Where the end-to-end backend calls the Copilot. The tests run one at a time, so only
// one stand-in listens at once.
const COPILOT_PORT = 8007;
export const COPILOT_URL = `http://127.0.0.1:${String(COPILOT_PORT)}`;

/** A payload the app sends the Copilot, with the handler's sign-in. */
export interface CopilotPayload {
  operation: "take_turn" | "answer_confirmation";
  conversation_id: string;
  turn_id: string;
  message?: string;
  answer?: "sign_off" | "cancel";
  sign_in: string;
}

/** The claims a scripted turn works on: one to send back, one that isn't waiting
 * to try to sign off, and one to pause on for the handler's confirmation. */
export interface Script {
  sendBack?: string;
  refuse?: string;
  pauseOn?: string;
}

type Reply = Record<string, unknown>;
type App = (method: string, path: string, body?: object) => Promise<Reply>;

const NOTE = "Please check the deductible again.";

/** Our app, as the handler whose sign-in came with the payload. A refusal comes back
 * as its reason. */
function asHandler(signIn: string): App {
  return async (method, path, body) => {
    const response = await fetch(`${BACKEND_URL}${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${signIn}`,
        "Content-Type": "application/json",
      },
      body: body && JSON.stringify(body),
    });
    const reply = (await response.json()) as Reply;
    if (response.ok) return reply;
    throw new Refused(String(reply.detail));
  };
}

class Refused extends Error {}

const settle = () => new Promise((done) => setTimeout(done, 150));

/** One card: started with the app, then finished with what came back, or refused. */
async function card(
  app: App,
  payload: CopilotPayload,
  call: { kind: string; name: string; inputs: Record<string, string> },
  work: () => Promise<unknown>,
  sources: object[] = [],
) {
  const path = `/api/conversations/${payload.conversation_id}/steps`;
  const step = await app("POST", path, {
    turn_id: payload.turn_id,
    main_input: Object.values(call.inputs)[0],
    ...call,
  });
  await settle();
  const ending = await work().then(
    (output) => ({
      state: "done",
      output: JSON.stringify(output),
      reason: null,
    }),
    (refusal: unknown) => {
      if (!(refusal instanceof Refused)) throw refusal;
      return { state: "refused", output: "", reason: refusal.message };
    },
  );
  await app("PUT", `${path}/${String(step.step_id)}`, { ...ending, sources });
}

const turnPath = (payload: CopilotPayload, end: string) =>
  `/api/conversations/${payload.conversation_id}/turns/${payload.turn_id}/${end}`;

const answered = (signedOff: string, sentBack?: string) =>
  [
    `I've signed off ${signedOff}, which is now paid.`,
    "",
    "| Claim | What I did | Who | What happens next |",
    "|---|---|---|---|",
    ...(sentBack
      ? [
          `| ${sentBack} | Sent back with your note | Dana Whitfield | The agent decides it again |`,
        ]
      : []),
    `| ${signedOff} | Signed off and paid | Dana Whitfield | Nothing, it's decided |`,
  ].join("\n");

/** A turn: a lookup, a lookup in the context layer, then the script's action,
 * refusal and pause. With nothing to pause on it ends with its answer. */
async function takeTurn(app: App, payload: CopilotPayload, script: Script) {
  const looked = script.pauseOn ?? "CLM-1001";
  await card(
    app,
    payload,
    { kind: "claims", name: "get_claim", inputs: { claim_id: looked } },
    () => app("GET", `/api/claims/${looked}`),
  );
  await card(
    app,
    payload,
    { kind: "context", name: "lookup_term", inputs: { term: "unattended" } },
    () => Promise.resolve({ term: "Unattended" }),
    [
      {
        file: "glossary.yaml",
        system: "Policy admin",
        owner: "Data governance",
      },
    ],
  );
  if (script.sendBack) {
    const inputs = { claim_id: script.sendBack, note: NOTE };
    await card(
      app,
      payload,
      { kind: "action", name: "send_back", inputs },
      () =>
        app("POST", `/api/claims/${inputs.claim_id}/send-back`, { note: NOTE }),
    );
  }
  if (script.refuse) {
    const inputs = { claim_id: script.refuse };
    await card(app, payload, { kind: "action", name: "sign_off", inputs }, () =>
      app("POST", `/api/claims/${inputs.claim_id}/sign-off`),
    );
  }
  if (!script.pauseOn) {
    const answer = `${looked} is in the queue.`;
    await app("POST", turnPath(payload, "end"), {
      answer,
      model_calls: 2,
      cost: 0.0012,
    });
    return;
  }
  const inputs = { claim_id: script.pauseOn };
  await card(app, payload, { kind: "action", name: "sign_off", inputs }, () =>
    Promise.resolve("Asked for the handler's confirmation."),
  );
  await app("POST", turnPath(payload, "pause"), inputs);
}

/** The handler's answer to the card: a sign-off for real, or nothing paid. */
async function carryOn(app: App, payload: CopilotPayload, script: Script) {
  const claimId = script.pauseOn ?? "";
  let answer = `I haven't signed off ${claimId}. What would you like me to do instead?`;
  if (payload.answer === "sign_off") {
    const inputs = { claim_id: claimId };
    await card(
      app,
      payload,
      { kind: "action", name: "sign_off_claim", inputs },
      () => app("POST", `/api/claims/${claimId}/sign-off`),
    );
    answer = answered(claimId, script.sendBack);
  }
  await app("POST", turnPath(payload, "end"), {
    answer,
    model_calls: 3,
    cost: 0.0021,
  });
}

/** A stand-in for the Copilot, which takes every payload and plays the script
 * through our app with the sign-in it was sent. It keeps the payloads, and anything
 * that went wrong playing them. */
export async function copilotStandIn(script: Script = {}) {
  const asked: CopilotPayload[] = [];
  const problems: string[] = [];
  const server = createServer((incoming, outgoing) => {
    let body = "";
    incoming.on("data", (chunk: Buffer) => {
      body += chunk.toString();
    });
    incoming.on("end", () => {
      const payload = JSON.parse(body) as CopilotPayload;
      asked.push(payload);
      outgoing
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify({ accepted: true }));
      const app = asHandler(payload.sign_in);
      const play = payload.operation === "take_turn" ? takeTurn : carryOn;
      play(app, payload, script).catch((problem: unknown) => {
        problems.push(String(problem));
      });
    });
  });
  await new Promise<void>((done) =>
    server.listen(COPILOT_PORT, "127.0.0.1", done),
  );
  const close = async () => {
    server.closeAllConnections();
    await new Promise((done) => server.close(done));
  };
  return { asked, problems, close };
}
