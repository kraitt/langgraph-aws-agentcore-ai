import type { Step } from "./api";
import { documentLabels, words } from "./format";

/** A file in the context layer, and where it comes from. */
export interface Source {
  file: string;
  system: string;
  owner: string;
  reviewed: string;
}

type Asked =
  | { tool: "lookup_term"; asked: { term: string } }
  | { tool: "describe_fields"; asked: { record: string } }
  | { tool: "get_plan"; asked: { plan: string } }
  | { tool: "get_claim_rules" }
  | { tool: "search_reference_data" | "search_documents"; asked: Search }
  | { tool: "read_section"; asked: Section };

interface Search {
  query: string;
}

interface Section {
  document: keyof typeof documentLabels;
  number: number;
}

/** What the agent asked the context layer, and the answer. */
export type Lookup = Asked & {
  answer: { sources: Source[]; term?: string; title?: string };
};

export const lookupIn = (step: Step) => JSON.parse(step.content) as Lookup;

/** Text with its first letter in lower case, to carry on a sentence. */
export const lower = (text: string) =>
  text.charAt(0).toLowerCase() + text.slice(1);

/** What a lookup was for, such as Looked up the term Unattended. */
export function lookedUp(lookup: Lookup): string {
  switch (lookup.tool) {
    case "lookup_term":
      return `Looked up the term ${lookup.answer.term ?? lookup.asked.term}`;
    case "describe_fields":
      return `Looked up the fields of a ${lower(words(lookup.asked.record))}`;
    case "get_plan":
      return `Looked up the ${lookup.asked.plan} plan`;
    case "get_claim_rules":
      return "Looked up the claim rules";
    case "search_reference_data":
      return `Searched the reference data for “${lookup.asked.query}”`;
    case "search_documents":
      return `Searched the documents for “${lookup.asked.query}”`;
    case "read_section": {
      const { document, number } = lookup.asked;
      const title = lookup.answer.title ?? "";
      return `Read section ${String(number)} of the ${lower(documentLabels[document])}, ${title}`;
    }
  }
}
