import { useId } from "react";
import type { Answer, Confirmation } from "./conversation";
import { money } from "./format";

const claimLink = (claimId: string) =>
  `#/claims/${encodeURIComponent(claimId)}`;

interface ConfirmationCardProps {
  card: Confirmation;
  busy: boolean;
  error?: string;
  onAnswer: (answer: Answer) => void;
}

/** What the Copilot will pay, read from our records, with the handler's two
 * answers. Nothing is paid until they press Sign off and pay. */
export function ConfirmationCard({
  card,
  busy,
  error,
  onAnswer,
}: Readonly<ConfirmationCardProps>) {
  const titleId = useId();
  return (
    <section className="confirmation" aria-labelledby={titleId}>
      <h3 id={titleId}>Sign off and pay {card.claim_id}?</h3>
      <dl>
        <div>
          <dt>Claim</dt>
          <dd>
            <a href={claimLink(card.claim_id)}>{card.claim_id}</a>
          </dd>
        </div>
        <div>
          <dt>Customer</dt>
          <dd>{card.customer_name}</dd>
        </div>
        <div>
          <dt>Amount to pay</dt>
          <dd>{money(card.amount)}</dd>
        </div>
        <div>
          <dt>The agent&apos;s reason</dt>
          <dd>{card.reason}</dd>
        </div>
      </dl>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            onAnswer("sign_off");
          }}
        >
          Sign off and pay
        </button>
        <button
          type="button"
          className="quiet"
          disabled={busy}
          onClick={() => {
            onAnswer("cancel");
          }}
        >
          Cancel
        </button>
      </div>
    </section>
  );
}

const CHOSEN: Record<Answer, string> = {
  sign_off: "Sign off and pay",
  cancel: "Cancel",
};

/** A confirmation the handler has answered, where the card stood. */
export function Answered({
  card,
  answer,
}: Readonly<{ card: Confirmation; answer: Answer }>) {
  return (
    <p className="answered">
      You chose {CHOSEN[answer]} for{" "}
      <a href={claimLink(card.claim_id)} className="mono">
        {card.claim_id}
      </a>
      , <span className="mono">{money(card.amount)}</span>.
    </p>
  );
}
