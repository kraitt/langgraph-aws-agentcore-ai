import type { ClaimSummary, Run, RunClaim } from "./api";
import { getLatestDispatch, listClaims } from "./api";
import { RunPanel } from "./RunPanel";
import { StartDispatch } from "./StartDispatch";
import { Loading, PageHeader } from "./ui";
import { Unreachable } from "./Unreachable";
import {
  STATUSES,
  cost,
  date,
  decisionLabel,
  duration,
  money,
  statusLabels,
  words,
} from "./format";
import { usePolling } from "./usePolling";

function StateCounts({ claims }: Readonly<{ claims: ClaimSummary[] }>) {
  const counts = STATUSES.map((status) => ({
    status,
    count: claims.filter((claim) => claim.status === status).length,
  }));
  return (
    <div className="panel state-summary">
      <div className="state-bar" aria-hidden="true">
        {counts
          .filter(({ count }) => count > 0)
          .map(({ status, count }) => (
            <span
              key={status}
              className={`segment status-${status}`}
              style={{ flexGrow: count }}
            />
          ))}
      </div>
      <ul className="state-counts" aria-label="Claims by state">
        {counts.map(({ status, count }) => (
          <li key={status}>
            <span className={`swatch status-${status}`} />
            <span className="count">{count}</span> {statusLabels[status]}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function StatusPill({
  status,
}: Readonly<{ status: ClaimSummary["status"] }>) {
  return (
    <span className={`pill status-${status}`}>{statusLabels[status]}</span>
  );
}

interface ClaimRowProps {
  claim: ClaimSummary;
  /** Whether there's a latest dispatch, so the row has its Time and Cost cells. */
  dispatched: boolean;
  /** The claim's work in the latest dispatch, if it was one of its claims. */
  worked: RunClaim | undefined;
}

function ClaimRow({ claim, dispatched, worked }: Readonly<ClaimRowProps>) {
  return (
    <tr className={worked ? "in-dispatch" : ""}>
      <td className="nowrap">
        <a href={`#/claims/${claim.claim_id}`}>{claim.claim_id}</a>
      </td>
      <td>{claim.customer_name}</td>
      <td>{words(claim.claim_type)}</td>
      <td className="nowrap">{date(claim.submitted_on)}</td>
      <td className="amount">{money(claim.amount_claimed)}</td>
      <td>
        <StatusPill status={claim.status} />
      </td>
      <td>{claim.decision && decisionLabel(claim.status, claim.decision)}</td>
      <td className="amount">
        {claim.payout !== null && claim.decision === "approve"
          ? money(claim.payout)
          : ""}
      </td>
      {dispatched && (
        <>
          <td className="amount">{worked && duration(worked.seconds)}</td>
          <td className="amount">{worked && cost(worked.cost)}</td>
        </>
      )}
    </tr>
  );
}

/** The latest dispatch's claims by claim ID, so each queue row finds its own. */
function workedClaims(run: Run | null | undefined) {
  return new Map(run?.claims.map((claim) => [claim.claim_id, claim]));
}

export function Queue() {
  const { data: claims, failed } = usePolling(listClaims);
  const { data: run, refresh } = usePolling(getLatestDispatch);
  const dispatched = Boolean(run);
  const worked = workedClaims(run);
  return (
    <section className="page queue-page">
      <PageHeader
        title="Travel Insurance Claims Queue"
        lede="Every claim, with where it has got to. Start a dispatch to have the agents work the waiting claims, and open a claim to see its work or sign off its payout."
      />
      {failed && <Unreachable />}
      {!claims && !failed && <Loading what="the queue" />}
      {claims && (
        <>
          <StateCounts claims={claims} />
          <StartDispatch run={run} onChange={refresh} />
          {run && <RunPanel run={run} />}
          <div className="panel table-panel">
            <table aria-label="The claims queue">
              <thead>
                <tr>
                  <th scope="col">Claim</th>
                  <th scope="col">Customer</th>
                  <th scope="col">Type</th>
                  <th scope="col">Submitted</th>
                  <th scope="col" className="amount">
                    Claimed
                  </th>
                  <th scope="col">Status</th>
                  <th scope="col">Decision</th>
                  <th scope="col" className="amount">
                    Payout
                  </th>
                  {dispatched && (
                    <>
                      <th scope="col" className="amount">
                        Time
                      </th>
                      <th scope="col" className="amount">
                        Cost
                      </th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {claims.map((claim) => (
                  <ClaimRow
                    key={claim.claim_id}
                    claim={claim}
                    dispatched={dispatched}
                    worked={worked.get(claim.claim_id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
