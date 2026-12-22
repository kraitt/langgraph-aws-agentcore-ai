import { beforeEach, expect, it, vi } from "vitest";
import {
  accessToken,
  freshToken,
  NOT_READY,
  signIn,
  signOut,
  WRONG_PASSWORD,
} from "./auth";

// The other tests stand in for this module; these run it, and Amplify beneath it, on
// a stand-in for Cognito's API.
vi.unmock("./auth");

const DANA = "dana.whitfield@undercover.com";
const MARCUS = "marcus.oyelaran@undercover.com";

interface Reply {
  status: number;
  body: unknown;
}
const cognito = vi.fn<(call: string, input: Input) => Reply>();

interface Input {
  AuthFlow?: string;
  AuthParameters?: { USERNAME: string; PASSWORD: string };
  ClientId?: string;
}

const base64url = (value: unknown) =>
  btoa(JSON.stringify(value)).replaceAll("=", "");

/** A token with some minutes left, whose signature nobody reads in the browser. */
function signed(claims: object, minutesLeft: number) {
  const iat = Math.floor(Date.now() / 1000);
  const timed = { ...claims, iat, exp: iat + minutesLeft * 60 };
  return `${base64url({ alg: "RS256" })}.${base64url(timed)}.signature`;
}

/** An access token for a user. */
const token = (username: string, minutesLeft = 60) =>
  signed({ sub: username, username, origin_jti: "origin" }, minutesLeft);

const session = (accessToken: string): Reply => ({
  status: 200,
  body: {
    AuthenticationResult: {
      AccessToken: accessToken,
      IdToken: signed({ sub: "a-user", "cognito:username": "a-user" }, 60),
      RefreshToken: "refresh-token",
      ExpiresIn: 3600,
      TokenType: "Bearer",
    },
  },
});

const refusal = (type: string, message: string): Reply => ({
  status: 400,
  body: { __type: type, message },
});

const calls = () => cognito.mock.calls.map(([call]) => call);

/** Sign in as Dana to a session with some minutes left, whose renewal gets a reply. */
async function signedIn(minutesLeft: number, renewal: Reply) {
  cognito.mockReturnValueOnce(session(token(DANA, minutesLeft)));
  await signIn(DANA, "the-password");
  cognito.mockReset().mockReturnValue(renewal);
  return accessToken();
}

beforeEach(async () => {
  vi.stubEnv("COGNITO_USER_POOL_ID", "eu-west-2_TestPool1");
  vi.stubEnv("COGNITO_CLIENT_ID", "test-client");
  vi.stubGlobal(
    "fetch",
    (url: URL, init: { headers: HeadersInit; body: string }) => {
      expect(String(url)).toBe("https://cognito-idp.eu-west-2.amazonaws.com/");
      const call = new Headers(init.headers).get("x-amz-target") ?? "";
      const { status, body } = cognito(
        call.replace("AWSCognitoIdentityProviderService.", ""),
        JSON.parse(init.body) as Input,
      );
      return Promise.resolve(new Response(JSON.stringify(body), { status }));
    },
  );
  cognito.mockReset().mockReturnValue({ status: 200, body: {} });
  await signOut();
  cognito.mockClear();
});

it("signs in with the email and password, and keeps the session", async () => {
  const dana = token(DANA);
  cognito.mockReturnValue(session(dana));
  await signIn(DANA, "the-password");
  expect(cognito).toHaveBeenCalledExactlyOnceWith(
    "InitiateAuth",
    expect.objectContaining({
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: DANA, PASSWORD: "the-password" },
      ClientId: "test-client",
    }),
  );
  expect(await accessToken()).toBe(dana);
});

it("says a wrong password doesn't match a handler", async () => {
  cognito.mockReturnValue(
    refusal("NotAuthorizedException", "Incorrect username or password."),
  );
  await expect(signIn(DANA, "wrong")).rejects.toThrow(WRONG_PASSWORD);
  expect(await accessToken()).toBeUndefined();
});

it("passes on why Cognito refuses a sign-in for another reason", async () => {
  cognito.mockReturnValue(
    refusal("NotAuthorizedException", "Password attempts exceeded"),
  );
  await expect(signIn(DANA, "the-password")).rejects.toThrow(
    "Password attempts exceeded",
  );
});

it("says when an account still has a temporary password", async () => {
  cognito.mockReturnValue({
    status: 200,
    body: {
      ChallengeName: "NEW_PASSWORD_REQUIRED",
      ChallengeParameters: { requiredAttributes: "[]", userAttributes: "{}" },
      Session: "challenge",
    },
  });
  await expect(signIn(DANA, "temporary")).rejects.toThrow(NOT_READY);
});

it("signs in over a session that's still saved", async () => {
  await signedIn(60, { status: 200, body: {} });
  const marcus = token(MARCUS);
  cognito.mockImplementation((call) =>
    call === "InitiateAuth" ? session(marcus) : { status: 200, body: {} },
  );
  await signIn(MARCUS, "the-password");
  expect(await accessToken()).toBe(marcus);
});

it("signs out of Cognito and forgets the session", async () => {
  await signedIn(60, { status: 200, body: {} });
  await signOut();
  expect(calls()).toEqual(["RevokeToken"]);
  expect(await accessToken()).toBeUndefined();
});

it("renews a session with 19 minutes left before handing it on", async () => {
  const renewed = token(DANA);
  const old = await signedIn(19, session(renewed));
  expect(old).not.toBe(renewed);
  expect(await freshToken()).toBe(renewed);
  expect(calls()).toEqual(["GetTokensFromRefreshToken"]);
});

it("hands on a session with 21 minutes left as it is", async () => {
  const old = await signedIn(21, session(token(DANA)));
  expect(await freshToken()).toBe(old);
  expect(cognito).not.toHaveBeenCalled();
});

it("has nothing to hand on when nobody is signed in", async () => {
  expect(await freshToken()).toBeUndefined();
});

it("has nothing to hand on once Cognito has ended the session", async () => {
  await signedIn(
    5,
    refusal("NotAuthorizedException", "Refresh Token has been revoked"),
  );
  expect(await freshToken()).toBeUndefined();
});

it("passes on a renewal that fails", async () => {
  await signedIn(5, refusal("InvalidParameterException", "Something is off"));
  await expect(freshToken()).rejects.toThrow("Something is off");
});
