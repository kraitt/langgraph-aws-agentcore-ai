/** Our records as they're stored, for the Data page: `api.ts` fetches them. */

/** One of our tables in DynamoDB, by its name here and there, with its key fields. */
export interface DataTable {
  name: string;
  table_name: string;
  keys: string[];
}

/** A page of a table's items as they're stored, with the marker for the next page. */
export interface DataPage {
  table: DataTable;
  items: Record<string, unknown>[];
  next: string | null;
}

/** An object or a list inside a record. */
export type Nested = Record<string, unknown> | unknown[];

/** A value as text, without quotes around a string. */
export const text = (value: unknown) =>
  typeof value === "string" ? value : JSON.stringify(value);

/** What a string holds as JSON, or undefined when it's only text. */
export function parsed(value: string): unknown {
  try {
    return JSON.parse(value);
  } catch {
    return undefined;
  }
}

/** The object or list a value is, or holds as JSON in a string, as a step's
 * content does. Undefined for anything else. */
export function nested(value: unknown): Nested | undefined {
  const found = typeof value === "string" ? parsed(value) : value;
  return typeof found === "object" && found !== null
    ? (found as Nested)
    : undefined;
}

/** How much an object or a list holds, such as 3 fields or 1 entry. */
export function size(value: Nested) {
  const count = Object.keys(value).length;
  const [one, many] = Array.isArray(value)
    ? ["entry", "entries"]
    : ["field", "fields"];
  return `${String(count)} ${count === 1 ? one : many}`;
}

const HIGHLIGHTS = 6;
const HIGHLIGHT_LENGTH = 60;

/** The fields that tell a record from the others at a glance: the first few
 * that hold a value, its own before those of the objects inside it. It leaves
 * out the keys, which are shown already, and lists. */
export function highlights(
  record: Record<string, unknown>,
  keys: string[],
): [string, string][] {
  const own: [string, string][] = [];
  const inner: [string, string][] = [];
  for (const [name, value] of Object.entries(record)) {
    const inside = nested(value);
    if (inside) {
      if (!Array.isArray(inside)) inner.push(...highlights(inside, keys));
    } else if (!keys.includes(name) && value !== null && value !== "") {
      const whole = text(value);
      own.push([
        name,
        whole.length > HIGHLIGHT_LENGTH
          ? `${whole.slice(0, HIGHLIGHT_LENGTH)}…`
          : whole,
      ]);
    }
  }
  return [...own, ...inner].slice(0, HIGHLIGHTS);
}
