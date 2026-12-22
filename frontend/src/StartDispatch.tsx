import { useState } from "react";
import { AgentsAtOnce } from "./AgentsAtOnce";
import type { Run } from "./api";
import { cancelDispatch, startDispatch } from "./api";
import { ResetClaims } from "./ResetClaims";
import { useCancel } from "./useCancel";
import { useStart } from "./useStart";

interface StartDispatchProps {
  /** The latest dispatch, if there is one. */
  run?: Run | null;
  /** Called once a dispatch has started or a cancel was answered. */
  onChange?: () => void;
}

const nothing = () => undefined;

/** Start a dispatch with N claim agents at once, through the backend, or cancel the one
 * that's running, with the same button. */
export function StartDispatch({
  run,
  onChange = nothing,
}: Readonly<StartDispatchProps>) {
  const [concurrency, setConcurrency] = useState("3");
  const start = useStart(() =>
    startDispatch(Number(concurrency)).then(onChange),
  );
  const { running, cancelling, cancel, ...refused } = useCancel(
    run,
    cancelDispatch,
    onChange,
  );
  const error = running ? refused.error : start.error;

  return (
    <form
      className="panel start-form"
      aria-label="Start a dispatch"
      onSubmit={start.onSubmit}
    >
      <p className="muted">
        A dispatch works every claim left in progress, then every waiting claim,
        oldest submitted first.
      </p>
      <div className="start-form-fields">
        <AgentsAtOnce value={concurrency} onChange={setConcurrency} />
        {running ? (
          <button type="button" disabled={cancelling} onClick={cancel}>
            {cancelling ? "Cancelling…" : "Cancel dispatch"}
          </button>
        ) : (
          <button type="submit" disabled={start.busy}>
            Start a dispatch
          </button>
        )}
        <ResetClaims />
      </div>
      {cancelling && (
        <p role="status">
          The dispatch is being cancelled. No more claims start, and the agents
          are finishing the step they&apos;re on.
        </p>
      )}
      {start.started && !cancelling && (running || !run) && (
        <p role="status">
          The dispatch has started. Its claims show below as they&apos;re
          worked.
        </p>
      )}
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
