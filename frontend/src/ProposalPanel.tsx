import { useId, useState } from "react";
import type { Round, Version } from "./api";
import { approveProposal, rejectProposal } from "./api";
import { modelName } from "./format";
import { useMe } from "./me";
import { kindOf, stageLabels } from "./round";
import { Confirmed, DiffView, LineCounts, NotAllowed } from "./ui";
import { useStart } from "./useStart";

type Kind = ReturnType<typeof kindOf>;

/** The proposal waiting for a handler: what it changes and why, with Approve,
 * which asks in our dialog, and Reject, which asks for a reason. */
export function ProposalPanel({
  round,
  versions,
  limit,
  onReviewed,
}: Readonly<{
  round: Round;
  versions: Version[];
  limit: number;
  onReviewed: () => void;
}>) {
  const me = useMe();
  const { proposal } = round;
  if (!proposal) return null;
  const kind = kindOf(proposal.tool);
  return (
    <section className="panel" aria-labelledby="proposal-title">
      <h2 id="proposal-title">
        {stageLabels[kind === "change" ? "change_waiting" : "recipe_waiting"]}
      </h2>
      <p className="proposal-reason">{proposal.args.reason}</p>
      {kind === "change" && <ModelChange round={round} versions={versions} />}
      {!round.draft_changed && (
        <p className="diff-counts">
          <LineCounts lines={round.proposal_diff} /> lines
        </p>
      )}
      {round.draft_changed ? (
        <p className="alert" role="alert">
          Someone has changed this proposal&apos;s text in Amazon Bedrock, so it
          can&apos;t be approved. Reject it, and the improver can propose again.
        </p>
      ) : round.proposal_diff.length > 0 ? (
        <DiffView
          lines={round.proposal_diff}
          label={
            kind === "change"
              ? "The instructions' changes"
              : "The recipe's changes"
          }
        />
      ) : (
        <p className="muted">No lines changed.</p>
      )}
      {me?.can_approve_over_limit ? (
        <Review
          // A new proposal, after a decision, starts the review afresh.
          key={`${round.round_id} ${String(round.decisions.length)}`}
          round={round}
          kind={kind}
          onReviewed={onReviewed}
        />
      ) : (
        <NotAllowed
          action="approve or reject the improver's proposals"
          limit={limit}
        />
      )}
    </section>
  );
}

function ModelChange({
  round,
  versions,
}: Readonly<{ round: Round; versions: Version[] }>) {
  const before = versions.find(
    (version) => version.version === round.version_before,
  );
  const { model, reasoning_effort } = round.proposal?.args ?? {};
  if (!before || !model || !reasoning_effort) return null;
  return (
    <dl className="facts across">
      <div>
        <dt>Model before</dt>
        <dd>
          {modelName(round.models, before.model, before.reasoning_effort)}
        </dd>
      </div>
      <div>
        <dt>Model after</dt>
        <dd>{modelName(round.models, model, reasoning_effort)}</dd>
      </div>
    </dl>
  );
}

function Review({
  round,
  kind,
  onReviewed,
}: Readonly<{ round: Round; kind: Kind; onReviewed: () => void }>) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const reasonId = useId();
  const formId = useId();
  const reject = useStart(async () => {
    await rejectProposal(round.round_id, reason.trim());
    setRejecting(false);
    setReason("");
    onReviewed();
  });
  return (
    <div className="review">
      <div className="actions">
        <Confirmed
          label="Approve"
          title={`Approve the ${kind}?`}
          confirmLabel={`Approve the ${kind}`}
          act={() => approveProposal(round.round_id)}
          onDone={onReviewed}
        >
          <p>
            {kind === "change"
              ? "The change becomes a version under test, and the improver has it evaluated. It becomes the current version only if the business's rule keeps it."
              : "The new recipe becomes the current recipe, which the next round follows."}
          </p>
        </Confirmed>
        <button
          type="button"
          className="quiet"
          aria-expanded={rejecting}
          aria-controls={formId}
          onClick={() => {
            setRejecting(!rejecting);
          }}
        >
          Reject
        </button>
      </div>
      {rejecting && (
        <form id={formId} className="note-form" onSubmit={reject.onSubmit}>
          <label htmlFor={reasonId}>Why reject it?</label>
          <textarea
            id={reasonId}
            required
            rows={3}
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
            }}
          />
          <p className="muted">
            The improver reads your reason and may propose again.
          </p>
          <button type="submit" disabled={reject.busy || !reason.trim()}>
            Reject the {kind}
          </button>
          {reject.error && (
            <p className="alert" role="alert">
              {reject.error}
            </p>
          )}
        </form>
      )}
    </div>
  );
}
