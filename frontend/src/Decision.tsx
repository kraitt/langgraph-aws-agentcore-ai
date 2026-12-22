import { useState } from "react";
import type { Claim, Handler } from "./api";
import { signOff } from "./api";
import { CalculationTable } from "./CalculationTable";
import { decisionLabel, inWords, money, when } from "./format";
import { useMe } from "./me";
import { SendBack } from "./SendBack";

function Payment({ claim }: Readonly<{ claim: Claim }>) {
  const signedOff =
    claim.signed_off_by_name && claim.signed_off_at
      ? `Signed off by ${claim.signed_off_by_name} on ${when(claim.signed_off_at)}.`
      : null;
  if (claim.paid_amount !== null) {
    const on = claim.paid_at ? ` on ${when(claim.paid_at)}` : "";
    return (
      <p className="payment paid">
        Paid {money(claim.paid_amount)}
        {on}.{signedOff && ` ${signedOff}`}
      </p>
    );
  }
  if (
    claim.status === "awaiting_sign_off" &&
    claim.payout !== null &&
    claim.copy_of
  ) {
    return (
      <p className="payment waiting">
        The payment of {money(claim.payout)} is held for a sign-off, which
        nobody gives a copy.
      </p>
    );
  }
  if (claim.status === "awaiting_sign_off" && claim.payout !== null) {
    return (
      <p className="payment waiting">
        {claim.payment_refused
          ? `The Gateway refused the payment of ${money(claim.payout)}`
          : `The payment of ${money(claim.payout)} is over the approval limit of ${money(claim.approval_limit ?? 0)}`}
        , so it waits for a handler&apos;s sign-off.
      </p>
    );
  }
  return <p className="payment">Not paid yet.</p>;
}

interface SignOffProps {
  claim: Claim;
  handlers: Handler[];
  onAnswered: () => void;
}

/** "Sign off and pay" and "Send back" for a handler who can sign off over the
 * limit, and for anyone else, why they can't and who can. */
function SignOff({ claim, handlers, onAnswered }: Readonly<SignOffProps>) {
  const me = useMe();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  if (!me?.can_approve_over_limit) {
    const able = handlers
      .filter((handler) => handler.can_approve_over_limit)
      .map((handler) => handler.name);
    return (
      <p className="note">
        You can&apos;t sign off{" "}
        {claim.payment_refused
          ? "a payment the Gateway refused"
          : `payouts over ${money(claim.approval_limit ?? 0)}`}
        . {inWords(able)} can.
      </p>
    );
  }

  async function submit() {
    setBusy(true);
    setError(undefined);
    try {
      await signOff(claim.claim_id);
      onAnswered();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="sign-off">
      <button type="button" disabled={busy} onClick={() => void submit()}>
        Sign off and pay
      </button>
      <SendBack claimId={claim.claim_id} onSentBack={onAnswered} />
      {error && (
        <p className="alert" role="alert">
          The sign-off didn&apos;t go through: {error}
        </p>
      )}
    </div>
  );
}

function undecided(claim: Claim) {
  if (claim.status === "left_for_handler") {
    return "The agent couldn't finish this claim in two tries, so it is left for a handler. The steps show what went wrong.";
  }
  if (claim.status === "sent_back") {
    return "A handler sent this claim back to the agent. It is waiting for the next dispatch.";
  }
  if (claim.status === "in_progress") {
    return "The agent is working on this claim.";
  }
  if (claim.failures > 0) {
    return "The agent's first try at this claim failed, so it is back in the queue to be tried again.";
  }
  return "The agent hasn't worked this claim yet.";
}

interface DecisionProps {
  claim: Claim;
  handlers: Handler[];
  onAnswered: () => void;
}

export function Decision({
  claim,
  handlers,
  onAnswered,
}: Readonly<DecisionProps>) {
  let body;
  if (!claim.decision) {
    body = <p className="muted">{undecided(claim)}</p>;
  } else {
    const approved = claim.decision === "approve";
    body = (
      <>
        <p className="outcome">
          <span>{decisionLabel(claim.status, claim.decision)}</span>
          {approved && claim.payout !== null && (
            <span className="mono">{money(claim.payout)}</span>
          )}
        </p>
        <p className="reason">{claim.reason}</p>
        <p className="section">{claim.section}</p>
        {claim.calculation && (
          <CalculationTable calculation={claim.calculation} />
        )}
        {claim.decided_by && claim.decided_at && (
          <p className="section">
            Decided by {claim.decided_by} on {when(claim.decided_at)}, under
            version {claim.manual_version} of the claims manual.
          </p>
        )}
        {approved && <Payment claim={claim} />}
        {claim.status === "awaiting_sign_off" && !claim.copy_of && (
          <SignOff claim={claim} handlers={handlers} onAnswered={onAnswered} />
        )}
      </>
    );
  }
  return (
    <section className="panel decision" aria-labelledby="decision-heading">
      <h2 id="decision-heading">Decision</h2>
      {body}
    </section>
  );
}
