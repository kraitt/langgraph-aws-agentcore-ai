import type { AllowedModel, Settings } from "./api";
import { chooseJudge } from "./api";
import { changedBy, modelName } from "./format";
import { ModelPicker } from "./ModelPicker";

interface Props {
  settings: Settings;
  models: AllowedModel[];
  /** Whether the handler may change it, or only see it. */
  able: boolean;
  onChanged: () => void;
}

/** The model that grades evaluations, which a handler who can change the settings can
 * change. */
export function JudgeModel({
  settings: { judge, changes },
  models,
  able,
  onChanged,
}: Readonly<Props>) {
  return (
    <section className="panel start-form" aria-labelledby="judge-heading">
      <h2 id="judge-heading">The judge&apos;s model</h2>
      <p className="muted">
        The model on Amazon Bedrock that grades the claim agent&apos;s reasons
        against our handlers&apos; in each evaluation, once each claim is
        decided. It has 60 seconds for each, and 60 seconds at the end for all
        those left, so a slow model may leave some claims not graded.
      </p>
      <p>Current: {modelName(models, judge.model, judge.reasoning_effort)}</p>
      {able && (
        <ModelPicker
          // It starts again from the judge there is whenever anyone changes it.
          key={`${judge.reasoning_effort} ${judge.model}`}
          current={judge}
          models={models}
          label="Change the judge"
          title="Change the judge's model?"
          act={chooseJudge}
          onChanged={onChanged}
        >
          <p>
            It grades the evaluations started from now on. A round that&apos;s
            already open keeps the judge it started with.
          </p>
          <p>
            Two judges may not grade alike, so a round compares only the grades
            of its own. The next round may first evaluate the current version
            again, which counts towards its spending limit.
          </p>
        </ModelPicker>
      )}
      <p className="changed">
        {changes.judge ? changedBy(changes.judge) : "Never changed."}
      </p>
    </section>
  );
}
