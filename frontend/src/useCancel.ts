import { useState } from "react";
import type { RunStatus } from "./api";
import { message } from "./format";

interface Cancellable {
  run_id: string;
  status: RunStatus;
  cancelling?: boolean;
}

/** Cancelling the latest run of a kind while it's running, by the call given: whether
 * that's under way, from the click until the run stops, and why it was refused. What
 * was asked of an earlier run says nothing about this one. */
export function useCancel(
  run: Cancellable | null | undefined,
  send: (runId: string) => Promise<unknown>,
  onChange: () => void,
) {
  const [asked, setAsked] = useState<{ runId: string; error?: string }>();
  const running = run?.status === "running";
  const ours = running && asked?.runId === run.run_id ? asked : undefined;
  const underWay = ours !== undefined && !ours.error;

  async function ask(runId: string) {
    setAsked({ runId });
    try {
      await send(runId);
    } catch (failure) {
      setAsked({ runId, error: message(failure) });
    }
    onChange();
  }

  return {
    running,
    cancelling: running && (run.cancelling === true || underWay),
    error: ours?.error,
    cancel: () => {
      if (run) void ask(run.run_id);
    },
  };
}
