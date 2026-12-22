import { useCallback } from "react";
import type { Claim, Customer, Policy } from "./api";
import {
  getClaim,
  getCustomer,
  getEvaluation,
  getPolicy,
  listHandlers,
  listSteps,
} from "./api";
import { ContextUsed } from "./ContextUsed";
import { Decision } from "./Decision";
import { date, money, words } from "./format";
import { StatusPill } from "./Queue";
import { SentBack } from "./SentBack";
import { Steps } from "./Steps";
import { Loading, PageHeader } from "./ui";
import { usePolling } from "./usePolling";

async function loadClaim(claimId: string) {
  const claim = await getClaim(claimId);
  const signsOff = claim.status === "awaiting_sign_off" && !claim.copy_of;
  const [policy, customer, steps, handlers, evaluation] = await Promise.all([
    getPolicy(claim.policy_id),
    getCustomer(claim.customer_id),
    listSteps(claimId),
    signsOff ? listHandlers() : [],
    claim.evaluation_id ? getEvaluation(claim.evaluation_id) : null,
  ]);
  return { claim, policy, customer, steps, handlers, evaluation };
}

interface CopyNoteProps {
  copyOf: string;
  runId: string;
  number: number;
}

function CopyNote({ copyOf, runId, number }: Readonly<CopyNoteProps>) {
  return (
    <p className="panel copy-note">
      This claim is a copy of {copyOf} for{" "}
      <a href={`#/scoreboard/${runId}`}>evaluation {number}</a>. It never shows
      in the queue, and nobody signs it off: an approval held for a sign-off
      counts as finished.
    </p>
  );
}

function ClaimDetails({ claim }: Readonly<{ claim: Claim }>) {
  return (
    <section className="panel" aria-labelledby="claim-heading">
      <h2 id="claim-heading">The claim</h2>
      <blockquote className="story">{claim.story}</blockquote>
      <dl className="facts">
        <dt>Type</dt>
        <dd>{words(claim.claim_type)}</dd>
        <dt>Incident</dt>
        <dd>
          {date(claim.incident_date)}, {claim.incident_location}
        </dd>
        <dt>Submitted</dt>
        <dd>{date(claim.submitted_on)}</dd>
      </dl>
      <h3>Items claimed</h3>
      <div className="table-scroll">
        <table aria-label="Items claimed">
          <thead>
            <tr>
              <th scope="col">Item</th>
              <th scope="col">Category</th>
              <th scope="col" className="amount">
                Amount
              </th>
            </tr>
          </thead>
          <tbody>
            {claim.items.map((item) => (
              <tr key={item.description}>
                <td>{item.description}</td>
                <td>{words(item.category)}</td>
                <td className="amount">{money(item.amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" colSpan={2}>
                Amount claimed
              </th>
              <td className="amount">{money(claim.amount_claimed)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <h3>Documents</h3>
      <ul className="documents" aria-label="Documents">
        {claim.documents.map((document) => (
          <li key={document.name}>
            <strong>{document.name}</strong>{" "}
            <span className="muted">{words(document.type)}</span>
            <p>{document.content}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PolicyDetails({ policy }: Readonly<{ policy: Policy }>) {
  const { trip } = policy;
  return (
    <section className="panel" aria-labelledby="policy-heading">
      <h2 id="policy-heading">
        Policy <span className="mono">{policy.policy_id}</span>
      </h2>
      <dl className="facts">
        <dt>Plan</dt>
        <dd>{policy.plan_name}</dd>
        <dt>Add-ons</dt>
        <dd>
          {policy.add_ons.length > 0
            ? policy.add_ons.map(words).join(", ")
            : "None"}
        </dd>
        <dt>Bought</dt>
        <dd>
          {date(policy.purchased_on)}, through {policy.sold_through}
        </dd>
        <dt>Trip</dt>
        <dd>
          {trip.destination}, {date(trip.departs_on)} to {date(trip.returns_on)}
        </dd>
        <dt>Trip cost</dt>
        <dd>{money(trip.trip_cost)}</dd>
        <dt>Travelers</dt>
        <dd>{policy.travelers.join(", ")}</dd>
      </dl>
    </section>
  );
}

function CustomerDetails({ customer }: Readonly<{ customer: Customer }>) {
  return (
    <section className="panel" aria-labelledby="customer-heading">
      <h2 id="customer-heading">Customer</h2>
      <p>
        {customer.name}, a customer since {date(customer.customer_since)}.
      </p>
      <h3>Earlier claims</h3>
      {customer.previous_claims.length === 0 ? (
        <p className="muted">No earlier claims.</p>
      ) : (
        <ul className="history">
          {customer.previous_claims.map((earlier) => (
            <li key={earlier.claim_id}>
              <span className="mono">{earlier.claim_id}</span>{" "}
              {words(earlier.claim_type)}, filed {date(earlier.filed_on)}
              <p>{earlier.summary}</p>
              <p className="muted">
                {words(earlier.outcome)}
                {earlier.outcome === "approved" &&
                  `, paid ${money(earlier.amount_paid)}`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function ClaimPage({ claimId }: Readonly<{ claimId: string }>) {
  const load = useCallback(() => loadClaim(claimId), [claimId]);
  const { data, failed, refresh } = usePolling(load);
  return (
    <section className="page">
      <PageHeader
        title={<span className="mono">{claimId}</span>}
        badge={data && <StatusPill status={data.claim.status} />}
        lede={
          data
            ? `${data.claim.customer_name}: ${data.claim.summary}`
            : "The claim, its policy and customer, and the agent's work on it."
        }
      />
      {failed && (
        <p className="alert" role="alert">
          Claim {claimId} can&apos;t be loaded. Check the claim id, and that the
          backend is running with <code>npm run dev</code>.
        </p>
      )}
      {!data && !failed && <Loading what="the claim" />}
      {data && (
        <>
          {data.claim.copy_of &&
            data.claim.evaluation_id &&
            data.evaluation && (
              <CopyNote
                copyOf={data.claim.copy_of}
                runId={data.claim.evaluation_id}
                number={data.evaluation.number}
              />
            )}
          <div className="claim-grid">
            <div className="column">
              <Decision
                claim={data.claim}
                handlers={data.handlers}
                onAnswered={refresh}
              />
              <SentBack decisions={data.claim.sent_back} />
              <ContextUsed steps={data.steps} />
              <ClaimDetails claim={data.claim} />
            </div>
            <div className="column">
              <Steps steps={data.steps} />
              <PolicyDetails policy={data.policy} />
              <CustomerDetails customer={data.customer} />
            </div>
          </div>
        </>
      )}
    </section>
  );
}
