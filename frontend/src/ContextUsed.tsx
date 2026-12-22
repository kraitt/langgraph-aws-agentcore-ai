import type { Step } from "./api";
import { date } from "./format";
import type { Source } from "./lookups";
import { lookedUp, lookupIn } from "./lookups";

/** Each file the agent's lookups came from, with each lookup once, in the order it
 * first made them. */
function contextUsed(steps: Step[]) {
  const files = new Map<string, { source: Source; lookups: Set<string> }>();
  for (const step of steps.filter(({ kind }) => kind === "lookup")) {
    const lookup = lookupIn(step);
    for (const source of lookup.answer.sources) {
      const used = files.get(source.file) ?? { source, lookups: new Set() };
      used.lookups.add(lookedUp(lookup));
      files.set(source.file, used);
    }
  }
  return [...files.values()];
}

export function ContextUsed({ steps }: Readonly<{ steps: Step[] }>) {
  const files = contextUsed(steps);
  if (files.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="context-heading">
      <h2 id="context-heading">Context used</h2>
      {files.map(({ source, lookups }) => (
        <div className="context-file" key={source.file}>
          <h3 className="mono">{source.file}</h3>
          <p className="muted">
            {source.system}. Owned by {source.owner}, reviewed{" "}
            {date(source.reviewed)}.
          </p>
          <ul className="lookups" aria-label={source.file}>
            {[...lookups].map((lookup) => (
              <li key={lookup}>{lookup}</li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
