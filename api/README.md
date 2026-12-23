# UnderCover API

The FastAPI backend for UnderCover, a travel insurance claims platform. It keeps the claims queue and its records, enforces the payout rules, runs evaluations and rounds of improvement, and connects the dashboard to the claim agent and the Copilot.

Records are in DynamoDB, prompts in Amazon Bedrock Prompt Management, and sign-in is through Amazon Cognito. In production it runs on AWS Lambda, through Mangum.

## Getting started

This directory is the `api` package of a larger project, so run every command from the parent directory. It also reads `data/` and `context/` there when seeding, and serves the dashboard from `frontend/dist`.

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), AWS credentials with a region, a Cognito user pool, and the two prompts that `cdk deploy` creates in Bedrock.

```sh
npm run seed                      # Create the tables and rebuild the records
npm run dev                       # Start the app's services
uv run uvicorn api.main:app       # Start only the API
export AWS_DEFAULT_REGION=[region]
uv run pytest api/tests           # Run the tests, which never call AWS
```

Seeding erases existing records, except LangGraph's checkpoints. The API won't start until the records have been seeded by a matching build.

With the API running, its interactive documentation is at `/docs`.

## Configuration

| Variable | Purpose |
| --- | --- |
| `COGNITO_USER_POOL_ID` | User pool that signs access tokens (required) |
| `COGNITO_CLIENT_ID` | The dashboard's app client (required) |
| `COGNITO_ENDPOINT` | Stand-in for Cognito's public keys |
| `DYNAMODB_ENDPOINT` | Alternative DynamoDB endpoint, such as a local one |
| `UNDERCOVER_AGENT` | Agent address (default `http://127.0.0.1:8080`) |
| `UNDERCOVER_AGENT_RUNTIME` | Agent's AgentCore runtime, used instead of the address |
| `UNDERCOVER_COPILOT` | Copilot address (default `http://127.0.0.1:8081`) |
| `UNDERCOVER_COPILOT_RUNTIME` | Copilot's AgentCore runtime, used instead of the address |
| `UNDERCOVER_CLAIM_PROMPT`, `UNDERCOVER_RECIPE_PROMPT` | Prompt ARNs; found by name if unset |

## Authentication

Requests carry a Cognito access token as a bearer token. Each protected route accepts a signed-in handler, the agent (scope `undercover/agent`), or either.

## Layout

| Path | Contents |
| --- | --- |
| `main.py` | The app, most routes, and the Lambda handler |
| `models.py` | Request and response shapes |
| `auth.py` | Token checks and route guards |
| `store.py`, `tables.py` | DynamoDB access and table definitions |
| `db.py`, `seed.py`, `upgrade.py` | Seeding and migrating records |
| `configuration.py`, `prompts.py`, `publishing.py` | Settings, agent versions, and prompts in Bedrock |
| `payout.py`, `documents.py` | Payout rules, policy wording, and claims manual |
| `agent_service.py`, `copilot_service.py` | Calls to the agent and the Copilot |
| `conversations.py`, `data.py` | Routes for Copilot conversations and the Data page |
| `judge.py`, `scoring.py`, `improvement.py` | Grading, evaluation scores, and improvement rounds |
| `going.py`, `starting_over.py` | The work lock and resets |
| `instructions/` | The improver's instructions |
| `tests/` | Tests, with DynamoDB mocked by moto |
