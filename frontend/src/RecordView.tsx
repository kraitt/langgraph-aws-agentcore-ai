import { useState } from "react";
import type { Nested } from "./records";
import { highlights, nested, parsed, size } from "./records";

/** Text longer than this starts folded, showing only how it begins. */
const LONG_TEXT = 400;
/** A list longer than this starts folded. */
const SHORT_LIST = 5;
const OPENING = 160;

function Text({ value }: Readonly<{ value: string }>) {
  if (value.length > LONG_TEXT) {
    return (
      <details className="record-fold">
        <summary>
          {`${value.length.toLocaleString("en-US")} characters`}{" "}
          <span className="record-opening">{value.slice(0, OPENING)}…</span>
        </summary>
        <span className="value-text">{value}</span>
      </details>
    );
  }
  // Text such as "3", "null" or nothing at all keeps its quotes, or it would
  // read as a number, as null or as missing.
  const plain = value.trim() !== "" && parsed(value) === undefined;
  return (
    <span className="value-text">{plain ? value : JSON.stringify(value)}</span>
  );
}

/** A value by its type: an object or a list folds, even one stored as JSON in
 * a string, which it says. */
function Value({ value }: Readonly<{ value: unknown }>) {
  const inside = nested(value);
  if (inside) {
    const label = `${size(inside)}${typeof value === "string" ? ", stored as text" : ""}`;
    if (Object.keys(inside).length === 0) {
      return <span className="muted">{label}</span>;
    }
    return (
      <details
        className="record-fold"
        open={!Array.isArray(inside) || inside.length <= SHORT_LIST}
      >
        <summary>{label}</summary>
        <Fields fields={inside} />
      </details>
    );
  }
  if (typeof value === "string") return <Text value={value} />;
  return (
    <code className={value === null ? "muted" : `value-${typeof value}`}>
      {JSON.stringify(value)}
    </code>
  );
}

/** An object's fields by name, or a list's entries by their place in it. */
function Fields({ fields }: Readonly<{ fields: Nested }>) {
  return (
    <dl className="record-fields">
      {Object.entries(fields).map(([name, value]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

interface RecordProps {
  item: Record<string, unknown>;
  keys: string[];
}

/** A few of a record's fields on one line, to tell it from the others. */
export function RecordPreview({ item, keys }: Readonly<RecordProps>) {
  return (
    <span className="data-preview">
      {highlights(item, keys).map(([name, value], index) => (
        <span key={`${String(index)} ${name}`}>
          <span className="data-name">{name}</span> {value}{" "}
        </span>
      ))}
    </span>
  );
}

/** A whole record: its fields, its keys first, or its JSON as it's stored. */
export function RecordView({ item, keys }: Readonly<RecordProps>) {
  const [asJson, setAsJson] = useState(false);
  const [copied, setCopied] = useState<string>();
  const [failed, setFailed] = useState(false);
  const json = JSON.stringify(item, null, 2);

  async function copy() {
    try {
      await navigator.clipboard.writeText(json);
      setCopied(json);
      setFailed(false);
    } catch {
      // The browser refused, or the page isn't on https or localhost.
      setCopied(undefined);
      setFailed(true);
    }
  }

  return (
    <div className="record">
      <div className="actions">
        <button
          type="button"
          className="quiet"
          onClick={() => {
            setAsJson((shown) => !shown);
          }}
        >
          {asJson ? "Show fields" : "Show JSON"}
        </button>
        <button type="button" className="quiet" onClick={() => void copy()}>
          Copy JSON
        </button>
        {copied === json && <span role="status">Copied</span>}
      </div>
      {failed && (
        <p className="alert" role="alert">
          The browser wouldn&apos;t copy it. Press Show JSON, then select the
          text and copy it.
        </p>
      )}
      {asJson ? (
        <pre>{json}</pre>
      ) : (
        <Fields
          fields={{
            ...Object.fromEntries(keys.map((key) => [key, item[key]])),
            ...item,
          }}
        />
      )}
    </div>
  );
}
