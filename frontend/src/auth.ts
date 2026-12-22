import { Amplify } from "aws-amplify";
import * as cognito from "aws-amplify/auth";

/** The one place the dashboard reaches Cognito. */

export const WRONG_PASSWORD = "That email and password don't match a handler.";
export const NOT_READY =
  "Your account doesn't have its own password yet. Ask for it to be set, then sign in.";
// What Cognito says of a wrong password, and of an email it doesn't know.
const WRONG = "Incorrect username or password.";
const NOT_SET_UP =
  "Sign-in isn't set up. Add COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID to .env, then restart npm run dev.";

let configured = false;

function configure() {
  if (configured) return;
  const {
    COGNITO_USER_POOL_ID: userPoolId,
    COGNITO_CLIENT_ID: userPoolClientId,
    COGNITO_ENDPOINT: userPoolEndpoint,
  } = import.meta.env as Record<string, string | undefined>;
  if (!userPoolId || !userPoolClientId) throw new Error(NOT_SET_UP);
  Amplify.configure({
    Auth: { Cognito: { userPoolId, userPoolClientId, userPoolEndpoint } },
  });
  configured = true;
}

/** Sign in with a handler's email and password, or throw a message to show. */
export async function signIn(email: string, password: string) {
  // Amplify refuses a sign-in while another session is saved, as one still is when the
  // backend couldn't be reached.
  await signOut();
  const { isSignedIn } = await cognito
    .signIn({
      username: email,
      password,
      options: { authFlowType: "USER_PASSWORD_AUTH" },
    })
    .catch((failure: unknown) => {
      const wrong = failure instanceof Error && failure.message === WRONG;
      throw wrong ? new Error(WRONG_PASSWORD) : failure;
    });
  if (!isSignedIn) throw new Error(NOT_READY);
}

export async function signOut() {
  configure();
  await cognito.signOut();
}

async function session(forceRefresh = false) {
  configure();
  const { tokens } = await cognito.fetchAuthSession({ forceRefresh });
  return tokens?.accessToken;
}

/** The signed-in session's access token, renewed when it has expired. */
export async function accessToken() {
  return (await session())?.toString();
}

// A sign-in lasts an hour, and the Copilot carries it on into a turn that may take a
// while, so a sign-in handed on has at least this long left.
const LEFT_TO_HAND_ON = 20 * 60;

/** The access token to hand on to the Copilot, renewed first when the session has
 * less than 20 minutes left. */
export async function freshToken() {
  const token = await session();
  if (!token) return undefined;
  const left = (token.payload.exp ?? 0) - Date.now() / 1000;
  return (left >= LEFT_TO_HAND_ON ? token : await session(true))?.toString();
}
