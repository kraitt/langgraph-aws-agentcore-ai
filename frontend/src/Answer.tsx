import type { Parent, PhrasingContent, Root, RootContent, Text } from "mdast";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

const CLAIM_ID = /\bCLM-\d{4}(?:-E\d+)?\b/g;

/** A piece of text, with each claim id in it a link to the claim's page. */
function linked(text: Text): PhrasingContent[] {
  const parts: PhrasingContent[] = [];
  let from = 0;
  for (const found of text.value.matchAll(CLAIM_ID)) {
    const [claimId] = found;
    if (found.index > from) {
      parts.push({ type: "text", value: text.value.slice(from, found.index) });
    }
    parts.push({
      type: "link",
      url: `#/claims/${claimId}`,
      children: [{ type: "text", value: claimId }],
    });
    from = found.index + claimId.length;
  }
  if (from < text.value.length) {
    parts.push({ type: "text", value: text.value.slice(from) });
  }
  return parts;
}

/** Link the claim ids under a node, leaving links and code as they are. */
function linkClaims(node: Parent) {
  const children: RootContent[] = [];
  for (const child of node.children) {
    if (child.type === "text") {
      children.push(...linked(child));
      continue;
    }
    const isLink = child.type === "link" || child.type === "linkReference";
    if ("children" in child && !isLink) linkClaims(child);
    children.push(child);
  }
  node.children = children;
}

/** Our remark plugin: claim ids link to their pages. */
const remarkClaimLinks = () => (tree: Root) => {
  linkClaims(tree);
};

/** The Copilot's answer in markdown, with its tables and claim links, and no raw
 * HTML. */
export function Answer({ markdown }: Readonly<{ markdown: string }>) {
  return (
    <div className="answer">
      <Markdown
        remarkPlugins={[remarkGfm, remarkClaimLinks]}
        skipHtml
        components={{
          table: ({ children }) => (
            <div className="answer-table">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}
