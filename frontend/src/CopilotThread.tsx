import { Answer } from "./Answer";
import { Answered, ConfirmationCard } from "./ConfirmationCard";
import type {
  Answer as Choice,
  Conversation,
  CopilotStep,
  Turn,
} from "./conversation";
import { cost, duration, sentence } from "./format";
import { StepCard } from "./StepCard";

/** Where the confirmation card stands, and how its answer is going. */
export interface Confirming {
  busy: boolean;
  error?: string;
  onAnswer: (answer: Choice) => void;
}

export function WorkingIndicator() {
  return (
    <p className="working" role="status">
      <span className="dots" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      The Copilot is working
    </p>
  );
}

function Cards({ steps }: Readonly<{ steps: CopilotStep[] }>) {
  if (steps.length === 0) return null;
  return (
    <ol className="cards" aria-label="Steps">
      {steps.map((step) => (
        <StepCard key={step.step_id} step={step} />
      ))}
    </ol>
  );
}

const calls = (count: number) =>
  `${String(count)} model ${count === 1 ? "call" : "calls"}`;

/** The turn's model calls, their cost and the time it took, in small print. */
function SmallPrint({ turn }: Readonly<{ turn: Turn }>) {
  return (
    <p className="small-print">
      {calls(turn.model_calls ?? 0)} · {cost(turn.cost ?? 0)} ·{" "}
      {duration(turn.seconds)}
    </p>
  );
}

/** How the turn ended, if it has. */
function Ending({ turn }: Readonly<{ turn: Turn }>) {
  switch (turn.status) {
    case "done":
      return (
        <div className="reply">
          <Answer markdown={turn.answer ?? ""} />
          <SmallPrint turn={turn} />
        </div>
      );
    case "failed":
      return (
        <p className="alert turn-ending">
          The Copilot couldn&apos;t finish: {sentence(turn.error ?? "")}
        </p>
      );
    case "stopped":
      return (
        <p className="turn-ending stopped">
          This turn stopped before it finished. You can carry on with a new
          message.
        </p>
      );
    case "working":
      return <WorkingIndicator />;
    case "waiting":
      return null;
  }
}

interface TurnViewProps {
  turn: Turn;
  confirming: Confirming;
}

function TurnView({ turn, confirming }: Readonly<TurnViewProps>) {
  const { card, answered_at, answer_given } = turn;
  // The cards from before the pause, then the confirmation, then those after it.
  const before = turn.steps.filter(
    (step) => !answered_at || step.started_at < answered_at,
  );
  const after = turn.steps.slice(before.length);
  return (
    <li className="turn">
      <p className="said">{turn.message}</p>
      <Cards steps={before} />
      {card && turn.status === "waiting" && (
        <ConfirmationCard
          card={card}
          busy={confirming.busy}
          error={confirming.error}
          onAnswer={confirming.onAnswer}
        />
      )}
      {card && answer_given && <Answered card={card} answer={answer_given} />}
      <Cards steps={after} />
      <Ending turn={turn} />
    </li>
  );
}

interface ThreadProps {
  conversation?: Conversation;
  pending?: string;
  confirming: Confirming;
}

/** The conversation's turns, and a message on its way. */
export function Thread({
  conversation,
  pending,
  confirming,
}: Readonly<ThreadProps>) {
  return (
    <ol className="thread" aria-label="Conversation">
      {conversation?.turns.map((turn) => (
        <TurnView key={turn.turn_id} turn={turn} confirming={confirming} />
      ))}
      {pending && (
        <li className="turn">
          <p className="said">{pending}</p>
          <WorkingIndicator />
        </li>
      )}
    </ol>
  );
}
