import type { Round, Version } from "./api";
import {
  getSettings,
  listEvaluations,
  listHandlers,
  listRecipes,
  listRounds,
  listVersions,
  startRound,
  stopRound,
} from "./api";
import { useMe } from "./me";
import { ProposalPanel } from "./ProposalPanel";
import { ResetImprovement } from "./ResetImprovement";
import { isOpen } from "./round";
import { RoundPanel } from "./RoundPanel";
import { Recipes, Rounds } from "./Rounds";
import { Confirmed, Failed, Loading, NotAllowed, PageHeader } from "./ui";
import { usePolling } from "./usePolling";
import { useStart } from "./useStart";
import { VersionChart } from "./VersionChart";

async function loadImprovement() {
  const [rounds, recipes, versions, evaluations, handlers, settings] =
    await Promise.all([
      listRounds(),
      listRecipes(),
      listVersions(),
      listEvaluations(),
      listHandlers(),
      getSettings(),
    ]);
  return { rounds, recipes, versions, evaluations, handlers, settings };
}

type Loaded = Awaited<ReturnType<typeof loadImprovement>>;

export function Improvement() {
  const { data, failed, refresh } = usePolling(loadImprovement);
  return (
    <section className="page">
      <PageHeader
        title="Improvement"
        lede="Use self-improvement and recursive self-improvement with a goal of increasing claim agent accuracy."
      >
        {data && <RoundAction data={data} onDone={refresh} />}
      </PageHeader>
      {failed && <Failed what="The rounds" />}
      {!data && !failed && <Loading what="the rounds" />}
      {data && <Contents data={data} onDone={refresh} />}
    </section>
  );
}

function Contents({
  data,
  onDone,
}: Readonly<{ data: Loaded; onDone: () => void }>) {
  const round = data.rounds.at(0);
  return (
    <div className="column">
      {round && (
        <RoundPanel
          round={round}
          evaluations={data.evaluations
            .filter((evaluation) => evaluation.round_id === round.round_id)
            .sort((a, b) => a.number - b.number)}
          handlers={data.handlers}
        />
      )}
      {round?.status === "waiting" && (
        <ProposalPanel
          round={round}
          versions={data.versions}
          limit={data.settings.approval_limit}
          onReviewed={onDone}
        />
      )}
      <VersionsTried versions={data.versions} />
      <Rounds rounds={data.rounds} handlers={data.handlers} />
      <Recipes recipes={data.recipes} rounds={data.rounds} />
    </div>
  );
}

/** Start a round, or stop the open one, and reset improvement, for a handler
 * who can sign off over the limit; for anyone else, what they can't do and why. */
function RoundAction({
  data,
  onDone,
}: Readonly<{ data: Loaded; onDone: () => void }>) {
  const me = useMe();
  const latest = data.rounds.at(0);
  const open = latest && isOpen(latest) ? latest : undefined;
  if (!me?.can_approve_over_limit)
    return (
      <NotAllowed
        action={open ? "stop a round" : "start a round"}
        limit={data.settings.approval_limit}
      />
    );
  return (
    <div className="header-actions">
      {open ? (
        <StopRound round={open} onDone={onDone} />
      ) : (
        <StartRound onDone={onDone} />
      )}
      <ResetImprovement onReset={onDone} />
    </div>
  );
}

function StartRound({ onDone }: Readonly<{ onDone: () => void }>) {
  const { busy, error, onSubmit } = useStart(() => startRound().then(onDone));
  return (
    <form className="header-action" onSubmit={onSubmit}>
      <button type="submit" disabled={busy}>
        Start a round
      </button>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

function StopRound({
  round,
  onDone,
}: Readonly<{ round: Round; onDone: () => void }>) {
  return (
    <div className="header-action">
      <Confirmed
        label="Stop the round"
        title={`Stop round ${String(round.number)}?`}
        confirmLabel="Stop the round"
        quiet
        act={() => stopRound(round.round_id)}
        onDone={onDone}
      >
        <p>
          No more of its claims start and the improver stops. A version under
          test is rolled back, and the current version stays as it is.
        </p>
      </Confirmed>
    </div>
  );
}

function VersionsTried({ versions }: Readonly<{ versions: Version[] }>) {
  const tried = versions
    .filter((version) => version.round_id !== null)
    .sort((a, b) => a.version - b.version);
  return (
    <section className="panel" aria-labelledby="tried-title">
      <h2 id="tried-title">Versions tried</h2>
      {tried.length === 0 ? (
        <p className="state">No version tried yet. Start a round to try one.</p>
      ) : (
        <VersionChart
          first={versions.find((version) => version.version === 1)}
          tried={tried}
        />
      )}
    </section>
  );
}
