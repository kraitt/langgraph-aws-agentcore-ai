import { useId, useState } from "react";
import { sendBack } from "./api";
import { useStart } from "./useStart";

interface SendBackProps {
  claimId: string;
  onSentBack: () => void;
}

/** "Send back", which opens a form for the note the agent gets. */
export function SendBack({ claimId, onSentBack }: Readonly<SendBackProps>) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const noteId = useId();
  const formId = useId();
  const sending = useStart(async () => {
    await sendBack(claimId, note.trim());
    setOpen(false);
    setNote("");
    onSentBack();
  });
  return (
    <>
      <button
        type="button"
        className="quiet"
        aria-expanded={open}
        aria-controls={formId}
        onClick={() => {
          setOpen(!open);
        }}
      >
        Send back
      </button>
      {open && (
        <form id={formId} className="note-form" onSubmit={sending.onSubmit}>
          <label htmlFor={noteId}>What should the agent look at again?</label>
          <textarea
            id={noteId}
            required
            maxLength={1000}
            rows={3}
            value={note}
            onChange={(event) => {
              setNote(event.target.value);
            }}
          />
          <p className="muted">
            Up to 1,000 characters. The agent checks your note against the
            policy wording and the claims manual, and decides the claim again.
          </p>
          <button type="submit" disabled={sending.busy || !note.trim()}>
            Send back to the agent
          </button>
          {sending.error && (
            <p className="alert" role="alert">
              The claim wasn&apos;t sent back: {sending.error}
            </p>
          )}
        </form>
      )}
    </>
  );
}
