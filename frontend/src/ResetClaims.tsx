import { resetClaims } from "./api";
import { useMe } from "./me";
import { Confirmed } from "./ui";

const reload = () => {
  window.location.reload();
};

/** Reset the claims, for a handler who can sign off over the limit: the backend
 * starts the queue over and leaves the evaluations, then the page loads again on the
 * fresh records, the Copilot included. */
export function ResetClaims({
  onReset = reload,
}: Readonly<{ onReset?: () => void }>) {
  const me = useMe();
  if (!me?.can_approve_over_limit) return null;
  return (
    <Confirmed
      label="Reset claims"
      title="Reset the claims?"
      confirmLabel="Reset claims"
      quiet
      act={resetClaims}
      onDone={onReset}
    >
      <p>
        Every claim in the queue waits again, and every decision, payment,
        dispatch, change to the settings and Copilot conversation is deleted.
        This can&apos;t be undone.
      </p>
      <p>
        The evaluations stay, with their claims, grades and costs, and so do the
        rounds of improvement and the versions they ran on. The claim agent
        keeps its current instructions and model.
      </p>
    </Confirmed>
  );
}
