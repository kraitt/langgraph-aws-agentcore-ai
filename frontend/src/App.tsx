import { useEffect, useState, useSyncExternalStore } from "react";
import type { Handler } from "./api";
import { getMe } from "./api";
import { accessToken, signOut } from "./auth";
import { ClaimPage } from "./ClaimPage";
import { Copilot } from "./Copilot";
import { Configuration } from "./Configuration";
import { Data } from "./Data";
import { EvaluationPage } from "./EvaluationPage";
import { Improvement } from "./Improvement";
import { Me } from "./me";
import { Queue } from "./Queue";
import { Scoreboard } from "./Scoreboard";
import { Settings } from "./Settings";
import { SignIn } from "./SignIn";

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => {
    window.removeEventListener("hashchange", onChange);
  };
}

const currentHash = () => window.location.hash;

function NavLink({ href, active, label }: Readonly<NavLinkProps>) {
  return (
    <a href={href} aria-current={active ? "page" : undefined}>
      {label}
    </a>
  );
}

interface NavLinkProps {
  href: string;
  active: boolean;
  label: string;
}

function route(hash: string) {
  const claimId = /^#\/claims\/(.+)$/.exec(hash)?.[1];
  if (claimId) {
    const id = decodeURIComponent(claimId);
    return { section: "queue", page: <ClaimPage key={id} claimId={id} /> };
  }
  const runId = /^#\/scoreboard\/(.+)$/.exec(hash)?.[1];
  if (runId) {
    const id = decodeURIComponent(runId);
    return {
      section: "scoreboard",
      page: <EvaluationPage key={id} runId={id} />,
    };
  }
  if (hash === "#/scoreboard") {
    return { section: "scoreboard", page: <Scoreboard /> };
  }
  if (hash === "#/improvement") {
    return { section: "improvement", page: <Improvement /> };
  }
  // The instructions are part of the configuration now; old links still work.
  if (hash === "#/configuration" || hash === "#/instructions") {
    return { section: "configuration", page: <Configuration /> };
  }
  if (hash === "#/settings") {
    return { section: "settings", page: <Settings /> };
  }
  const data = /^#\/data(?:\/(.+))?$/.exec(hash);
  if (data) {
    const table = data[1] && decodeURIComponent(data[1]);
    return { section: "data", page: <Data table={table} /> };
  }
  return { section: "queue", page: <Queue /> };
}

/** The handler of the session saved in the browser, or null with none. */
async function whoIsSignedIn() {
  try {
    return (await accessToken()) ? await getMe() : null;
  } catch {
    return null;
  }
}

function Account({ me, onSignOut }: Readonly<AccountProps>) {
  return (
    <div className="account">
      <span>
        <strong>{me.name}</strong> <span className="muted">{me.role}</span>
      </span>
      <button type="button" className="quiet" onClick={onSignOut}>
        Sign out
      </button>
    </div>
  );
}

interface AccountProps {
  me: Handler;
  onSignOut: () => void;
}

export function App() {
  const hash = useSyncExternalStore(subscribe, currentHash);
  const { section, page } = route(hash);
  const [me, setMe] = useState<Handler | null>();

  useEffect(() => {
    let active = true;
    void whoIsSignedIn().then((found) => {
      if (active) setMe(found);
    });
    return () => {
      active = false;
    };
  }, []);

  async function leave() {
    await signOut();
    setMe(null);
  }

  return (
    <>
      <header className="masthead">
        <div className="masthead-column">
          <div className="masthead-bar">
            <a className="wordmark" href="#/">
              <Mark />
              UnderCover
            </a>
            {me && (
              <>
                <Navigation section={section} />
                <Account me={me} onSignOut={() => void leave()} />
              </>
            )}
          </div>
        </div>
      </header>
      <div className="desk">
        <div className="page-scroll">
          <main>
            {me === null && <SignIn onSignedIn={setMe} />}
            {me && <Me.Provider value={me}>{page}</Me.Provider>}
          </main>
        </div>
        {me && <Copilot key={me.handler_id} me={me} />}
      </div>
    </>
  );
}

/** UnderCover's mark: a U on the brand's blue. */
function Mark() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="6" fill="var(--brand)" />
      <path
        d="M10 9v8a6 6 0 0 0 12 0V9"
        fill="none"
        stroke="var(--on-brand)"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}

function Navigation({ section }: Readonly<{ section: string }>) {
  return (
    <nav aria-label="Main">
      <NavLink href="#/" active={section === "queue"} label="Claims queue" />
      <NavLink
        href="#/scoreboard"
        active={section === "scoreboard"}
        label="Evaluations"
      />
      <NavLink
        href="#/improvement"
        active={section === "improvement"}
        label="Improvement"
      />
      <NavLink
        href="#/configuration"
        active={section === "configuration"}
        label="Configuration"
      />
      <NavLink
        href="#/settings"
        active={section === "settings"}
        label="Settings"
      />
      <NavLink href="#/data" active={section === "data"} label="Data" />
    </nav>
  );
}
