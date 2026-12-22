// A stand-in for our Cognito user pool in the end-to-end tests, so they never reach
// the real one. It signs tokens with a key of its own, serves the public half where
// the backend looks for the pool's keys, and answers Amplify's sign-in, renewal and
// sign-out for the three handlers, with the test password, from any origin. Its token
// endpoint signs the agent in as its app client.
import { createSign, generateKeyPairSync, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";

const PORT = Number(process.env.COGNITO_PORT ?? 8004);
const POOL_ID = process.env.COGNITO_USER_POOL_ID ?? "";
const CLIENT_ID = process.env.COGNITO_CLIENT_ID ?? "";
const PASSWORD = process.env.HANDLER_PASSWORD ?? "";
const AGENT_CLIENT_ID = process.env.UNDERCOVER_AGENT_CLIENT_ID ?? "";
const AGENT_SECRET = process.env.AGENT_SECRET ?? "";
const ISSUER = `https://cognito-idp.${POOL_ID.split("_")[0]}.amazonaws.com/${POOL_ID}`;
const KID = "e2e";
const LIFETIME = 3600;

const handlers = JSON.parse(
  readFileSync(new URL("../data/handlers.json", import.meta.url), "utf8"),
);
const emails = new Set(handlers.map((handler) => handler.email));
const { privateKey, publicKey } = generateKeyPairSync("rsa", {
  modulusLength: 2048,
});
const jwk = {
  ...publicKey.export({ format: "jwk" }),
  kid: KID,
  alg: "RS256",
  use: "sig",
};

const base64url = (value) => Buffer.from(value).toString("base64url");

function token(claims) {
  const now = Math.floor(Date.now() / 1000);
  const payload = {
    ...claims,
    iss: ISSUER,
    origin_jti: randomUUID(),
    iat: now,
    exp: now + LIFETIME,
  };
  const signed = [{ alg: "RS256", kid: KID }, payload]
    .map((part) => base64url(JSON.stringify(part)))
    .join(".");
  const signature = createSign("SHA256").update(signed).sign(privateKey);
  return `${signed}.${signature.toString("base64url")}`;
}

const session = (email) => ({
  AccessToken: token({
    sub: email,
    username: email,
    client_id: CLIENT_ID,
    token_use: "access",
    scope: "aws.cognito.signin.user.admin",
  }),
  IdToken: token({
    sub: email,
    "cognito:username": email,
    aud: CLIENT_ID,
    token_use: "id",
  }),
  ExpiresIn: LIFETIME,
  TokenType: "Bearer",
});

const refused = (message) => ({
  status: 400,
  body: { __type: "NotAuthorizedException", message },
});

/** What each of the calls Amplify makes gets. */
const answers = {
  InitiateAuth: ({ AuthParameters: { USERNAME: email, PASSWORD: given } }) =>
    emails.has(email) && given === PASSWORD
      ? {
          ChallengeParameters: {},
          AuthenticationResult: {
            ...session(email),
            RefreshToken: base64url(email),
          },
        }
      : refused("Incorrect username or password."),
  GetTokensFromRefreshToken: ({ RefreshToken: given }) => ({
    AuthenticationResult: session(Buffer.from(given, "base64url").toString()),
  }),
  RevokeToken: () => ({}),
};

/** A token for the agent, which names no user, or a refusal as Cognito words it. */
function agentsToken(request, body) {
  const basic = Buffer.from(`${AGENT_CLIENT_ID}:${AGENT_SECRET}`);
  if (request.headers.authorization !== `Basic ${basic.toString("base64")}`) {
    return { status: 400, body: { error: "invalid_client" } };
  }
  const asked = new URLSearchParams(body);
  if (asked.get("grant_type") !== "client_credentials") {
    return { status: 400, body: { error: "unauthorized_client" } };
  }
  const access_token = token({
    sub: AGENT_CLIENT_ID,
    client_id: AGENT_CLIENT_ID,
    token_use: "access",
    scope: asked.get("scope"),
  });
  return {
    status: 200,
    body: { access_token, expires_in: LIFETIME, token_type: "Bearer" },
  };
}

function reply(request, response, status, body) {
  response.writeHead(status, {
    "Access-Control-Allow-Origin": request.headers.origin ?? "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers":
      request.headers["access-control-request-headers"] ?? "*",
    "Content-Type": "application/x-amz-json-1.1",
  });
  response.end(body === undefined ? undefined : JSON.stringify(body));
}

function answer(request, response, body) {
  if (request.method === "OPTIONS") return reply(request, response, 204);
  if (request.url === `/${POOL_ID}/.well-known/jwks.json`) {
    return reply(request, response, 200, { keys: [jwk] });
  }
  if (request.url === "/oauth2/token") {
    const given = agentsToken(request, body);
    return reply(request, response, given.status, given.body);
  }
  const call = String(request.headers["x-amz-target"]).split(".")[1];
  if (!(call in answers)) return reply(request, response, 404, {});
  const given = answers[call](JSON.parse(body));
  if (given.status) return reply(request, response, given.status, given.body);
  return reply(request, response, 200, given);
}

createServer((request, response) => {
  let body = "";
  request.on("data", (chunk) => {
    body += chunk.toString();
  });
  request.on("end", () => {
    answer(request, response, body);
  });
}).listen(PORT, "127.0.0.1");
