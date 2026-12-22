import type { KeyboardEvent } from "react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { Handler } from "./api";
import {
  answerConfirmation,
  getConversation,
  listConversations,
  sendMessage,
  startConversation,
} from "./api";
import type { Answer, ConversationSummary } from "./conversation";
import {
  OPEN_KEY,
  SUGGESTIONS,
  conversationKey,
  standing,
} from "./conversation";
import {
  ChevronIcon,
  CollapseIcon,
  CopilotIcon,
  PlusIcon,
  SendIcon,
} from "./CopilotIcons";
import { Thread } from "./CopilotThread";
import { date } from "./format";
import { Failed, Loading } from "./ui";
import { useConversation } from "./useConversation";

const reasonOf = (failure: unknown) =>
  failure instanceof Error ? failure.message : String(failure);

function Greeting({
  me,
  onAsk,
}: Readonly<{ me: Handler; onAsk: (message: string) => void }>) {
  const [firstName] = me.name.split(" ");
  return (
    <div className="greeting">
      <span className="greeting-mark">
        <CopilotIcon />
      </span>
      <h3>Hello, {firstName}</h3>
      <p>
        Ask me about the queue, a claim, a customer or our wording. I can also
        start the agent&apos;s work, and send decisions back or sign them off
        for you.
      </p>
      <ul className="suggestions" aria-label="Suggested questions">
        {SUGGESTIONS.map((question) => (
          <li key={question}>
            <button
              type="button"
              onClick={() => {
                onAsk(question);
              }}
            >
              {question}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface HistoryProps {
  list?: ConversationSummary[];
  failed: boolean;
  current?: string;
  onChoose: (conversationId: string) => void;
}

/** The handler's earlier conversations, newest first. */
function History({ list, failed, current, onChoose }: Readonly<HistoryProps>) {
  if (failed) return <Failed what="Your conversations" />;
  if (!list) return <Loading what="your conversations" />;
  return (
    <nav className="history" aria-label="Earlier conversations">
      {list.length === 0 ? (
        <p className="muted">No earlier conversations yet.</p>
      ) : (
        <ul>
          {list.map((conversation) => (
            <li key={conversation.conversation_id}>
              <button
                type="button"
                aria-current={
                  conversation.conversation_id === current ? "true" : undefined
                }
                onClick={() => {
                  onChoose(conversation.conversation_id);
                }}
              >
                <span className="history-title">{conversation.title}</span>
                <span className="history-when">
                  {date(conversation.created_at)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}

interface ComposerProps {
  disabled: boolean;
  placeholder: string;
  error?: string;
  onSend: (message: string) => Promise<boolean>;
}

/** The message box: Enter sends, and Shift+Enter starts a new line. */
function Composer({
  disabled,
  placeholder,
  error,
  onSend,
}: Readonly<ComposerProps>) {
  const [text, setText] = useState("");

  async function send() {
    const message = text.trim();
    if (!message || disabled) return;
    setText("");
    if (!(await onSend(message))) setText(message);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey) return;
    if (event.nativeEvent.isComposing) return;
    event.preventDefault();
    void send();
  }

  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      <div className="composer-box">
        <textarea
          aria-label="Ask the Copilot"
          placeholder={placeholder}
          value={text}
          disabled={disabled}
          maxLength={4000}
          rows={1}
          onChange={(event) => {
            setText(event.target.value);
          }}
          onKeyDown={onKeyDown}
        />
        <button
          type="submit"
          className="send"
          aria-label="Send"
          disabled={disabled || !text.trim()}
        >
          <SendIcon />
        </button>
      </div>
    </form>
  );
}

/** What the message box says: to wait, to answer the card, or to ask. */
function placeholder(busy: boolean, waiting: boolean) {
  if (busy) return "The Copilot is working…";
  if (waiting) return "Answer the confirmation first";
  return "Ask the Copilot";
}

/** Keep a scrolled box at its end as it grows, unless the handler scrolled up. */
function useStickToEnd(changes: string) {
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  useEffect(() => {
    const element = box.current;
    if (element && atEnd.current) element.scrollTop = element.scrollHeight;
  }, [changes]);
  const onScroll = () => {
    const element = box.current;
    if (!element) return;
    const below =
      element.scrollHeight - element.scrollTop - element.clientHeight;
    atEnd.current = below < 48;
  };
  return { box, onScroll };
}

function Panel({
  me,
  onCollapse,
}: Readonly<{ me: Handler; onCollapse: () => void }>) {
  const listId = useId();
  const [list, setList] = useState<ConversationSummary[]>();
  const [listFailed, setListFailed] = useState(false);
  const [showList, setShowList] = useState(false);
  const [chosen, setChosen] = useState(() =>
    localStorage.getItem(conversationKey(me.handler_id)),
  );
  const [pending, setPending] = useState<string>();
  const [error, setError] = useState<string>();
  const [answering, setAnswering] = useState(false);
  const [answerError, setAnswerError] = useState<string>();

  const loadList = useCallback(
    () =>
      listConversations().then(
        (found) => {
          setList(found);
          setListFailed(false);
        },
        () => {
          setListFailed(true);
        },
      ),
    [],
  );

  useEffect(() => {
    void loadList();
  }, [loadList]);

  // A conversation remembered from before is opened only once it's in the list:
  // after a reseed, or for another handler, it isn't.
  const current =
    chosen && list?.some((summary) => summary.conversation_id === chosen)
      ? chosen
      : undefined;
  const { conversation, failed, load, show } = useConversation(current);
  const status = standing(conversation);
  const steps = conversation?.turns.flatMap((turn) => turn.steps).length ?? 0;
  const { box, onScroll } = useStickToEnd(
    `${String(conversation?.turns.length)} ${String(steps)} ${String(status)} ${pending ?? ""}`,
  );

  function choose(conversationId: string | null) {
    if (conversationId) {
      localStorage.setItem(conversationKey(me.handler_id), conversationId);
    } else {
      localStorage.removeItem(conversationKey(me.handler_id));
    }
    setChosen(conversationId);
    setShowList(false);
    setError(undefined);
    setAnswerError(undefined);
  }

  async function ask(message: string) {
    setPending(message);
    setError(undefined);
    try {
      const started = current
        ? await sendMessage(current, message)
        : await startConversation(message);
      const opened = await getConversation(started.conversation_id);
      show(opened);
      if (!current) {
        const { conversation_id, title, created_at, updated_at } = opened;
        const summary = { conversation_id, title, created_at, updated_at };
        setList((earlier) => [
          summary,
          ...(earlier ?? []).filter(
            (c) => c.conversation_id !== conversation_id,
          ),
        ]);
        choose(conversation_id);
      }
      return true;
    } catch (failure) {
      setError(reasonOf(failure));
      if (!current) void loadList();
      return false;
    } finally {
      setPending(undefined);
    }
  }

  async function answer(choice: Answer) {
    if (!current) return;
    setAnswering(true);
    setAnswerError(undefined);
    try {
      await answerConfirmation(current, choice);
      await load();
    } catch (failure) {
      setAnswerError(reasonOf(failure));
    } finally {
      setAnswering(false);
    }
  }

  const busy = pending !== undefined || status === "working";
  const waiting = status === "waiting";
  const confirming = {
    busy: answering,
    error: answerError,
    onAnswer: (choice: Answer) => void answer(choice),
  };

  function body() {
    if (!list && !listFailed) return <Loading what="your conversations" />;
    if (current || pending) {
      return (
        <Thread
          conversation={current ? conversation : undefined}
          pending={pending}
          confirming={confirming}
        />
      );
    }
    return <Greeting me={me} onAsk={(question) => void ask(question)} />;
  }

  return (
    <aside className="copilot" aria-label="Copilot">
      <header className="copilot-head">
        <div className="copilot-title">
          <CopilotIcon />
          <h2>Copilot</h2>
          <button
            type="button"
            className="quiet icon-button"
            aria-label="Collapse the Copilot"
            title="Collapse the Copilot"
            onClick={onCollapse}
          >
            <CollapseIcon />
          </button>
        </div>
        <div className="copilot-tools">
          <button
            type="button"
            className="quiet"
            onClick={() => {
              choose(null);
            }}
          >
            <PlusIcon />
            New conversation
          </button>
          <button
            type="button"
            className="quiet"
            aria-expanded={showList}
            aria-controls={showList ? listId : undefined}
            onClick={() => {
              setShowList(!showList);
            }}
          >
            Earlier conversations
            <ChevronIcon />
          </button>
        </div>
        {showList && (
          <div id={listId}>
            <History
              list={list}
              failed={listFailed}
              current={current}
              onChoose={choose}
            />
          </div>
        )}
      </header>
      <div className="copilot-scroll" ref={box} onScroll={onScroll}>
        {failed && <Failed what="The conversation" />}
        {body()}
      </div>
      <footer className="copilot-foot">
        <Composer
          disabled={busy || waiting}
          placeholder={placeholder(busy, waiting)}
          error={error}
          onSend={ask}
        />
        <p className="signed-in-as">
          Signed in as <strong>{me.name}</strong>
        </p>
      </footer>
    </aside>
  );
}

/** The Copilot in a sidebar on every signed-in page: open the first time, and
 * collapsible to a slim tab, which this browser remembers. */
export function Copilot({ me }: Readonly<{ me: Handler }>) {
  const [open, setOpen] = useState(
    () => localStorage.getItem(OPEN_KEY) !== "false",
  );

  function openOrCollapse(next: boolean) {
    localStorage.setItem(OPEN_KEY, String(next));
    setOpen(next);
  }

  if (open) {
    return (
      <Panel
        me={me}
        onCollapse={() => {
          openOrCollapse(false);
        }}
      />
    );
  }
  return (
    <aside className="copilot-rail" aria-label="Copilot">
      <button
        type="button"
        aria-label="Open the Copilot"
        title="Open the Copilot"
        onClick={() => {
          openOrCollapse(true);
        }}
      >
        <CopilotIcon />
        <span className="rail-label" aria-hidden="true">
          Copilot
        </span>
      </button>
    </aside>
  );
}
