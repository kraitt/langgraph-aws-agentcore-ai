import type { AllowedModel, Configuration } from "./api";
import { chooseModel } from "./api";
import { modelName } from "./format";
import { ModelPicker } from "./ModelPicker";

interface Props {
  current: Configuration;
  models: AllowedModel[];
  /** Whether the handler may change it, or only see it. */
  able: boolean;
  onChanged: () => void;
}

/** The model the claim agent works on, which a handler who can change the settings
 * can change. */
export function ClaimAgentModel({
  current,
  models,
  able,
  onChanged,
}: Readonly<Props>) {
  return (
    <section className="panel start-form" aria-labelledby="model-heading">
      <h2 id="model-heading">The claim agent&apos;s model</h2>
      <p className="muted">
        The model on Amazon Bedrock that decides claims. Each change is a new
        version of its <a href="#/configuration">configuration</a>, with the
        same instructions. The evaluations&apos; judge is chosen below, and the
        Copilot has a model of its own.
      </p>
      <p>
        Current: version {current.version},{" "}
        {modelName(models, current.model, current.reasoning_effort)}
      </p>
      {able && (
        <ModelPicker
          // It starts again from the current version whenever anyone changes it.
          key={current.version}
          current={current}
          models={models}
          label="Change the model"
          title="Change the claim agent's model?"
          act={chooseModel}
          onChanged={onChanged}
        >
          <p>
            The claim agent decides claims with it from its next run, without an
            evaluation first. You can start one on the Evaluations page.
          </p>
        </ModelPicker>
      )}
    </section>
  );
}
