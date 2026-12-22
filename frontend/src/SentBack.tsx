import type { SentBack as Sent } from "./api";
import { CalculationTable } from "./CalculationTable";
import { money, when } from "./format";

/** The decisions handlers sent back to the agent, oldest first, each with its note. */
export function SentBack({ decisions }: Readonly<{ decisions: Sent[] }>) {
  if (decisions.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="sent-back-heading">
      <h2 id="sent-back-heading">Decisions sent back</h2>
      {decisions.map((sent) => (
        <article key={sent.sent_back_at} className="sent-back">
          <h3>Approval of {money(sent.payout)}</h3>
          <p>{sent.reason}</p>
          <p className="muted">{sent.section}</p>
          {sent.calculation && (
            <details>
              <summary>How the payout was worked out</summary>
              <CalculationTable calculation={sent.calculation} />
            </details>
          )}
          <div className="note">
            <p className="muted">
              {sent.sent_back_by_name} sent it back on {when(sent.sent_back_at)}
              :
            </p>
            <p className="note-text">{sent.note}</p>
          </div>
        </article>
      ))}
    </section>
  );
}
