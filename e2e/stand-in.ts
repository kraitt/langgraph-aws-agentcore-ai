import { createServer } from "node:http";

// Where the end-to-end backend calls the agent. The tests run one at a time, so only
// one stand-in listens at once.
const AGENT_PORT = 8003;

/** A payload the app sends the agent. */
export interface Payload {
  operation: string;
  run_id?: string;
  round_id?: string;
  proposal_id?: string;
}

/** A stand-in for the agent, which gives each payload the same reply, and the payloads
 * it's been sent. */
export async function standIn(reply: object) {
  const asked: Payload[] = [];
  const server = createServer((incoming, outgoing) => {
    if (
      `${incoming.method ?? ""} ${incoming.url ?? ""}` !== "POST /invocations"
    )
      throw new Error("The app called the agent at something else");
    let body = "";
    incoming.on("data", (chunk: Buffer) => {
      body += chunk.toString();
    });
    incoming.on("end", () => {
      asked.push(JSON.parse(body) as Payload);
      outgoing
        .writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify(reply));
    });
  });
  await new Promise<void>((done) =>
    server.listen(AGENT_PORT, "127.0.0.1", done),
  );
  const close = async () => {
    server.closeAllConnections();
    await new Promise((done) => server.close(done));
  };
  return { asked, close };
}
