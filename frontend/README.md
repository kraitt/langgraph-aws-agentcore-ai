# UnderCover Frontend

The dashboard for UnderCover, where claims handlers follow and sign off insurance claims processed by AI agents. It is a React and TypeScript single-page app built with Vite, with sign-in through Amazon Cognito.

## Pages

| Route | Page |
| --- | --- |
| `#/` | Claims queue |
| `#/claims/:id` | A claim, its decision and the agent's steps |
| `#/scoreboard` | Evaluations |
| `#/scoreboard/:id` | One evaluation's results |
| `#/improvement` | Improvement rounds |
| `#/configuration` | Configuration versions |
| `#/settings` | Settings and appearance |
| `#/data/:table` | Table browser |

The Copilot chat panel sits beside every page once signed in.

## Development

`package.json`, `tsconfig.json` and `.env` live in the repository root, so run these commands from there:

```sh
npm install
npm run dev                          # development
npm run build                        # production build
npx vitest run --root frontend       # frontend tests
pytest frontend/tests                # tests for server.py
```

The Vite dev server proxies `/api` to the backend.

## Configuration

`npm run dev` and `npm run build` read these from the root `.env`, or from the environment if there is no `.env`:

| Variable | Purpose |
| --- | --- |
| `COGNITO_USER_POOL_ID` | Cognito user pool (required) |
| `COGNITO_CLIENT_ID` | Cognito app client (required) |
| `COGNITO_ENDPOINT` | Custom Cognito endpoint (optional) |
| `VITE_UNDERCOVER_API` | Backend address; defaults to the page's own origin |

`BACKEND_URL` sets the dev proxy target and is read from the process environment only. It defaults to `http://127.0.0.1:8000`.

Only `VITE_` variables and the Cognito names above are exposed to the page, so never put a secret in them.

## Layout

- `src/` - pages, components, hooks and their tests
- `src/api.ts` - backend client and types
- `src/auth.ts` - all Cognito access
- `server.py` - Lambda handler that serves the build
- `tests/` - Python tests for `server.py`
- `Dockerfile` - Lambda image, built by `cdk deploy`
