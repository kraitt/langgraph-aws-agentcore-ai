import type { ReactNode } from "react";
import { useId, useState } from "react";
import type { AllowedModel, ModelChoice } from "./api";
import { modelName } from "./format";
import { Confirmed } from "./ui";

interface Props {
  current: ModelChoice;
  models: AllowedModel[];
  /** What the button says, such as Change the model. */
  label: string;
  title: string;
  act: (choice: ModelChoice) => Promise<unknown>;
  onChanged: () => void;
  /** What our dialog says will follow from the change. */
  children: ReactNode;
}

const keyOf = ({ model, reasoning_effort }: ModelChoice) =>
  `${reasoning_effort} ${model}`;

/** Each model at each of its efforts, after the current one if that's no longer
 * among them. */
function choicesOf(models: AllowedModel[], current: ModelChoice) {
  const allowed: ModelChoice[] = models.flatMap((found) =>
    found.reasoning_efforts.map((reasoning_effort) => ({
      model: found.model,
      reasoning_effort,
    })),
  );
  return allowed.some((choice) => keyOf(choice) === keyOf(current))
    ? allowed
    : [current, ...allowed];
}

/** A choice of model and effort, which our dialog confirms before it's changed. */
export function ModelPicker({
  current,
  models,
  label,
  title,
  act,
  onChanged,
  children,
}: Readonly<Props>) {
  const id = useId();
  const [key, setKey] = useState(keyOf(current));
  const choices = choicesOf(models, current);
  const { model, reasoning_effort } =
    choices.find((choice) => keyOf(choice) === key) ?? current;
  return (
    <div className="start-form-fields">
      <div>
        <label htmlFor={id}>Model and reasoning effort</label>
        <select
          id={id}
          value={key}
          onChange={(event) => {
            setKey(event.target.value);
          }}
        >
          {choices.map((choice) => (
            <option key={keyOf(choice)} value={keyOf(choice)}>
              {modelName(models, choice.model, choice.reasoning_effort)}
            </option>
          ))}
        </select>
      </div>
      {key === keyOf(current) ? (
        <button type="button" disabled>
          {label}
        </button>
      ) : (
        <Confirmed
          label={label}
          title={title}
          confirmLabel={label}
          act={() => act({ model, reasoning_effort })}
          onDone={onChanged}
        >
          <p>
            From {modelName(models, current.model, current.reasoning_effort)} to{" "}
            {modelName(models, model, reasoning_effort)}.
          </p>
          {children}
        </Confirmed>
      )}
    </div>
  );
}
