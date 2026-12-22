# End-to-end tests

Playwright tests for the UnderCover claims dashboard and its backend. Stand-ins replace Cognito, Bedrock, the agent and the Copilot, so the tests never reach the real services or call a model.

## Running

Run from the repository root, not from this directory, because the saved session path (`e2e/.auth/dana.json`) is relative to it:

```sh
npx playwright test                   # everything
npx playwright test e2e/run.spec.ts   # one file
npx playwright test --ui              # interactive
```

The tests must run one at a time: they share the backend's state, and the agent and Copilot stand-ins each listen on a fixed port.

## Ports

| Port | Service | Source |
|---|---|---|
| 8003 | Agent stand-in, started by individual tests | `stand-in.ts` |
| 8004 | Cognito stand-in (`COGNITO_PORT`) | `cognito.mjs` |
| 8005 | Bedrock stand-in for the judge (`JUDGE_PORT`) | `judge.mjs` |
| 8007 | Copilot stand-in, started by individual tests | `copilot-stand-in.ts` |
| 8100 | Backend under test | `handlers.ts` |

## Specs

| File | Covers |
|---|---|
| `sign-in.setup.ts` | Signs in as Dana Whitfield and saves the session |
| `sign-in.spec.ts` | Sign-in, sign-out and sign-off limits |
| `queue.spec.ts` | The claims queue |
| `claim.spec.ts` | A claim's page and its live steps |
| `run.spec.ts` | A dispatch's progress and summary |
| `agent.spec.ts` | Dispatches, evaluations, improvement rounds, sign-offs and send-backs |
| `harness.spec.ts` | Failed attempts, lookups and refusals |
| `scoreboard.spec.ts` | Evaluation results |
| `copilot.spec.ts` | The Copilot sidebar |
| `configuration.spec.ts` | The agent's configuration and versions |
| `settings.spec.ts` | Spending limit, models and appearance |
| `data.spec.ts` | The data browser |
| `reset.spec.ts` | Resetting claims and improvement |

## Writing tests

- Import `test` from `./api` for these fixtures:
  - `agent`: API requests signed in as the agent
  - `dana`: API requests signed in as Dana Whitfield
  - `asked`: starts an agent stand-in, lists the payloads it receives, and stops unfinished runs and rounds after the test
- Use `recordDecision` from `./api` to put a claim into a decided state.
- Test users and credentials are in `handlers.ts`. They only work against the Cognito stand-in.
- Pages start signed in as Dana. To start signed out, use `test.use({ storageState: { cookies: [], origins: [] } })`.
- State carries over between tests, so use a claim that no other test depends on.

`.auth/` and `test-results/` are generated; do not commit them.
