import { resetImprovement } from "./api";
import { Confirmed } from "./ui";

/** Reset improvement alone, leaving the claims queue and everything else. The
 * backend refuses while something is going. */
export function ResetImprovement({
  onReset,
}: Readonly<{ onReset: () => void }>) {
  return (
    <Confirmed
      label="Reset improvement"
      title="Reset improvement?"
      confirmLabel="Reset improvement"
      quiet
      act={resetImprovement}
      onDone={onReset}
    >
      <p>
        Every round and its evaluations are deleted, with every version and
        recipe after the first. The claim agent goes back to its first
        instructions and model, even if the model was chosen in the settings.
        This can&apos;t be undone.
      </p>
      <p>
        The claims queue, its decisions and payments, the evaluations you ran
        yourself, the other settings and the Copilot&apos;s conversations stay.
      </p>
    </Confirmed>
  );
}
