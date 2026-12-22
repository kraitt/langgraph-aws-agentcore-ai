import { useId } from "react";

const MAX_AGENTS = 25;

interface AgentsAtOnceProps {
  value: string;
  onChange: (value: string) => void;
}

/** The number of claim agents at once for a dispatch or an evaluation, 1 to 25. */
export function AgentsAtOnce({ value, onChange }: Readonly<AgentsAtOnceProps>) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id}>Claim agents at once</label>
      <input
        id={id}
        type="number"
        min={1}
        max={MAX_AGENTS}
        step={1}
        required
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
    </div>
  );
}
