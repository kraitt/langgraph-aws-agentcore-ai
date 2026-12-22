import type { SubmitEvent } from "react";
import { useState } from "react";
import { message } from "./format";

/** A start form's submit: busy while it asks the backend, then started or the refusal. */
export function useStart(start: () => Promise<unknown>) {
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStarted(false);
    setError(undefined);
    try {
      await start();
      setStarted(true);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => void submit(event);
  return { busy, started, error, onSubmit };
}
