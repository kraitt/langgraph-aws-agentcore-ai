import type { ReactNode } from "react";
import type { CardKind } from "./conversation";

/** The Copilot's icons, drawn inline like the mark, in the color of the text. */

function Icon({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <svg
      className="icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

/** The Copilot's own: a speech bubble with a spark in it. */
export function CopilotIcon() {
  return (
    <Icon>
      <path d="M5 4h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z" />
      <path
        d="M12 7.2l1.15 2.65L15.8 11l-2.65 1.15L12 14.8l-1.15-2.65L8.2 11l2.65-1.15z"
        fill="currentColor"
        stroke="none"
      />
    </Icon>
  );
}

const KINDS: Record<CardKind, ReactNode> = {
  // A claim form with its lines.
  claims: (
    <>
      <path d="M7 3h7l4 4v14H7z" />
      <path d="M14 3v4h4M10 12h5M10 16h5" />
    </>
  ),
  // A person.
  customers: (
    <>
      <circle cx="12" cy="8" r="3.5" />
      <path d="M5 20a7 7 0 0 1 14 0" />
    </>
  ),
  // An open book.
  context: (
    <>
      <path d="M3 5.5c3-1 6-1 9 1 3-2 6-2 9-1V19c-3-1-6-1-9 1-3-2-6-2-9-1z" />
      <path d="M12 6.5V20" />
    </>
  ),
  // A gauge, for the agent's work.
  work: (
    <>
      <path d="M4 17a8 8 0 1 1 16 0" />
      <path d="M12 17l4-5" />
    </>
  ),
  // A bookmark, for what it remembers.
  memory: <path d="M7 3h10v18l-5-4-5 4z" />,
  // A bolt, for an action that changes something.
  action: <path d="M13 2 5 14h6l-1 8 8-12h-6z" />,
};

export function KindIcon({ kind }: Readonly<{ kind: CardKind }>) {
  return <Icon>{KINDS[kind]}</Icon>;
}

export function PlusIcon() {
  return (
    <Icon>
      <path d="M12 5v14M5 12h14" />
    </Icon>
  );
}

export function ChevronIcon() {
  return (
    <Icon>
      <path d="m6 9 6 6 6-6" />
    </Icon>
  );
}

/** A panel closing to the right. */
export function CollapseIcon() {
  return (
    <Icon>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M15 4v16M8 10l2 2-2 2" />
    </Icon>
  );
}

export function SendIcon() {
  return (
    <Icon>
      <path d="M5 12h13M13 6l6 6-6 6" />
    </Icon>
  );
}
