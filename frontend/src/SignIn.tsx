import { useState } from "react";
import type { SubmitEvent } from "react";
import type { Handler } from "./api";
import { getMe } from "./api";
import { signIn, signOut, WRONG_PASSWORD } from "./auth";

const NOT_A_HANDLER = "Sign in as a handler to do this.";

/** The handler the backend finds for the new session. Anyone else is signed out. */
async function me() {
  try {
    return await getMe();
  } catch (failure) {
    await signOut();
    const notAHandler =
      failure instanceof Error && failure.message === NOT_A_HANDLER;
    throw notAHandler ? new Error(WRONG_PASSWORD) : failure;
  }
}

interface SignInProps {
  onSignedIn: (handler: Handler) => void;
}

export function SignIn({ onSignedIn }: Readonly<SignInProps>) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await signIn(email, password);
      onSignedIn(await me());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setBusy(false);
    }
  }

  return (
    <div className="sign-in">
      <section className="panel" aria-labelledby="sign-in-heading">
        <h1 id="sign-in-heading">Sign in</h1>
        <p className="muted">
          Sign in with your UnderCover email to work the claims queue.
        </p>
        <form aria-label="Sign in" onSubmit={(event) => void submit(event)}>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            name="email"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
            }}
          />
          <label htmlFor="password">Password</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
            }}
          />
          <button type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          {error && (
            <p className="alert" role="alert">
              {error}
            </p>
          )}
        </form>
      </section>
    </div>
  );
}
