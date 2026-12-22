// A stand-in for Amazon Bedrock's ConverseStream API in the end-to-end tests, so the
// judge never reaches a model, whichever is chosen. Every claim gets the same answer:
// a B, on the same grounds and not the same section. Converse itself is a 404.
import { createServer } from "node:http";
import { crc32 } from "node:zlib";

const PORT = Number(process.env.JUDGE_PORT ?? 8005);

// One event in the binary format of AWS's event streams: the lengths and their
// checksum, the headers, the payload as JSON, and a checksum of it all.
function framed(name, payload) {
  const headers = Buffer.concat(
    Object.entries({ ":message-type": "event", ":event-type": name }).map(
      ([key, value]) => {
        const length = Buffer.alloc(2);
        length.writeUInt16BE(Buffer.byteLength(value));
        return Buffer.concat([
          Buffer.from([Buffer.byteLength(key)]),
          Buffer.from(key),
          Buffer.from([7]),
          length,
          Buffer.from(value),
        ]);
      },
    ),
  );
  const body = Buffer.from(JSON.stringify(payload));
  const prelude = Buffer.alloc(12);
  prelude.writeUInt32BE(prelude.length + headers.length + body.length + 4, 0);
  prelude.writeUInt32BE(headers.length, 4);
  prelude.writeUInt32BE(crc32(prelude.subarray(0, 8)), 8);
  const event = Buffer.concat([prelude, headers, body]);
  const checksum = Buffer.alloc(4);
  checksum.writeUInt32BE(crc32(event));
  return Buffer.concat([event, checksum]);
}

const answer = Buffer.concat([
  framed("messageStart", { role: "assistant" }),
  framed("contentBlockDelta", {
    contentBlockIndex: 0,
    delta: { reasoningContent: { text: "The grounds match." } },
  }),
  framed("contentBlockStop", { contentBlockIndex: 0 }),
  framed("contentBlockDelta", {
    contentBlockIndex: 1,
    delta: { text: '{"grade": "B", "same_grounds": true, ' },
  }),
  framed("contentBlockDelta", {
    contentBlockIndex: 1,
    delta: { text: '"same_section": false}' },
  }),
  framed("contentBlockStop", { contentBlockIndex: 1 }),
  framed("messageStop", { stopReason: "end_turn" }),
  framed("metadata", {
    usage: { inputTokens: 400, outputTokens: 200, totalTokens: 600 },
    metrics: { latencyMs: 1 },
  }),
]);

createServer((request, response) => {
  request.resume();
  request.on("end", () => {
    const route = `${request.method ?? ""} ${request.url ?? ""}`;
    if (/^POST \/model\/[^/]+\/converse-stream$/.test(route)) {
      response.writeHead(200, {
        "Content-Type": "application/vnd.amazon.eventstream",
      });
      response.end(answer);
      return;
    }
    response.writeHead(route === "GET /health" ? 200 : 404, {
      "Content-Type": "application/json",
    });
    response.end("{}");
  });
}).listen(PORT, "127.0.0.1");
