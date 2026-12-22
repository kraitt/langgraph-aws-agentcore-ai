import type { ReactNode } from "react";
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { DiffLine } from "./api";
import { message, money } from "./format";
import { useMe } from "./me";

/** The pieces every page is built from, so each looks and behaves the same. */

interface PageHeaderProps {
  title: ReactNode;
  lede: ReactNode;
  badge?: ReactNode;
  children?: ReactNode;
}

/** The page's name, with its status if it has one, and what it's for, with
 * anything that belongs beside them. */
export function PageHeader({
  title,
  lede,
  badge,
  children,
}: Readonly<PageHeaderProps>) {
  return (
    <header className="page-header">
      <div>
        <div className="page-title">
          <h1>{title}</h1>
          {badge}
        </div>
        <p className="lede">{lede}</p>
      </div>
      {children}
    </header>
  );
}

export type Tone = "green" | "marigold" | "coral" | "cerulean" | "raspberry";

/** A state as a color and a word, so it never rests on the color alone. */
export function StatusBadge({
  tone,
  label,
}: Readonly<{ tone: Tone; label: string }>) {
  return <span className={`pill tone-${tone}`}>{label}</span>;
}

export function Loading({ what }: Readonly<{ what: string }>) {
  return (
    <p className="state" role="status">
      Loading {what}…
    </p>
  );
}

/** What to do when the backend can't be reached; the page keeps trying. */
export function Failed({ what }: Readonly<{ what: string }>) {
  return (
    <p className="alert" role="alert">
      {what} can&apos;t be loaded. Check that the backend is running with{" "}
      <code>npm run dev</code>, and this page will update on its own.
    </p>
  );
}

export function Empty({ children }: Readonly<{ children: ReactNode }>) {
  return <p className="state">{children}</p>;
}

interface ConfirmDialogProps {
  title: string;
  confirmLabel: string;
  busy?: boolean;
  error?: string;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}

/** A confirmation in our own dialog, never the browser's. Escape cancels. It's drawn
 * on the page's body, since the page's header cuts off anything inside it. */
export function ConfirmDialog({
  title,
  confirmLabel,
  busy = false,
  error,
  onConfirm,
  onCancel,
  children,
}: Readonly<ConfirmDialogProps>) {
  const titleId = useId();
  const cancel = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancel.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [onCancel]);

  return createPortal(
    <div className="scrim">
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <h2 id={titleId}>{title}</h2>
        {children}
        {error && (
          <p className="alert" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <button
            type="button"
            className="quiet"
            ref={cancel}
            onClick={onCancel}
          >
            Cancel
          </button>
          <button type="button" disabled={busy} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

const SIGNS: Record<DiffLine["kind"], string> = {
  hunk: "",
  context: " ",
  added: "+",
  removed: "−",
};

const SPOKEN: Record<DiffLine["kind"], string> = {
  hunk: "",
  context: "",
  added: "Added: ",
  removed: "Removed: ",
};

/** Where a stretch of changes starts, from difflib's "@@ -4,7 +4,8 @@". */
function where(hunk: string) {
  const line = /\+(\d+)/.exec(hunk)?.[1];
  return line ? `Around line ${line}` : hunk;
}

/** The lines that changed, with a few around each: additions and removals in
 * color, each with its sign, and a word for screen readers. */
export function DiffView({
  lines,
  label,
}: Readonly<{ lines: DiffLine[]; label: string }>) {
  return (
    <ol className="diff" aria-label={label}>
      {lines.map((line, index) => (
        <li key={index} className={`diff-${line.kind}`}>
          <span className="sign" aria-hidden="true">
            {SIGNS[line.kind]}
          </span>
          <span className="visually-hidden">{SPOKEN[line.kind]}</span>
          {line.kind === "hunk" ? where(line.text) : line.text}
        </li>
      ))}
    </ol>
  );
}

/** How many lines a diff adds and removes, such as +12 −3, a count of none in
 * gray. */
export function LineCounts({ lines }: Readonly<{ lines: DiffLine[] }>) {
  const added = lines.filter((line) => line.kind === "added").length;
  const removed = lines.filter((line) => line.kind === "removed").length;
  return (
    <span className="nowrap">
      <span className={added ? "added-count" : "muted"}>+{added}</span>{" "}
      <span className={removed ? "removed-count" : "muted"}>−{removed}</span>
    </span>
  );
}

/** What the signed-in handler can't do and why, in place of the button. */
export function NotAllowed({
  action,
  limit,
}: Readonly<{ action: string; limit: number }>) {
  const me = useMe();
  return (
    <p className="not-allowed">
      Only a handler who can sign off payouts over{" "}
      <span className="mono">{money(limit)}</span> can {action}.{" "}
      {me?.name ?? "You"} can&apos;t.
    </p>
  );
}

interface ConfirmedProps {
  label: string;
  title: string;
  confirmLabel: string;
  quiet?: boolean;
  act: () => Promise<unknown>;
  check?: () => string | undefined;
  onDone: () => void;
  children: ReactNode;
}

/** A button that asks first in our dialog, then acts, showing any refusal. */
export function Confirmed({
  label,
  title,
  confirmLabel,
  quiet = false,
  act,
  check,
  onDone,
  children,
}: Readonly<ConfirmedProps>) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function confirm() {
    const problem = check?.();
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await act();
      setOpen(false);
      onDone();
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        className={quiet ? "quiet" : undefined}
        onClick={() => {
          setError(undefined);
          setOpen(true);
        }}
      >
        {label}
      </button>
      {open && (
        <ConfirmDialog
          title={title}
          confirmLabel={confirmLabel}
          busy={busy}
          error={error}
          onConfirm={() => void confirm()}
          onCancel={() => {
            setOpen(false);
          }}
        >
          {children}
        </ConfirmDialog>
      )}
    </>
  );
}
