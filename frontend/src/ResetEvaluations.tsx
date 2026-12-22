import { resetEvaluations } from "./api";
import { useMe } from "./me";
import { Confirmed } from "./ui";

/** Delete every evaluation, for a handler who can sign off over the limit. The
 * backend refuses while something is going or a round is open. */
export function ResetEvaluations({
  onReset,
}: Readonly<{ onReset: () => void }>) {
  const me = useMe();
  if (!me?.can_approve_over_limit) return null;
  return (
    <Confirmed
      label="Reset evaluation"
      title="Reset the evaluations?"
      confirmLabel="Reset evaluation"
      quiet
      act={resetEvaluations}
      onDone={onReset}
    >
      <p>
        Every evaluation is deleted, those that rounds of improvement ran
        included, with its claims, decisions, grades and costs. This can&apos;t
        be undone.
      </p>
      <p>
        The claims queue, the rounds and the claim agent&apos;s versions stay,
        but the versions lose their scores, and each round&apos;s cost no longer
        counts its evaluations.
      </p>
    </Confirmed>
  );
}
