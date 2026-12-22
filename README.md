# UnderCover Travel Insurance Claims Processing

This repository is inspired by the following repositories:
- https://github.com/ed-donner/undercover (from Ed Donner [Udemy course](https://github.com/aws-solutions-library-samples/guidance-for-multi-agent-orchestration-using-bedrock-agentcore-on-aws))
- https://github.com/aws-solutions-library-samples/guidance-for-multi-agent-orchestration-using-bedrock-agentcore-on-aws

A claims platform for UnderCover Travel Insurance, a fictional insurer. AI agents built with LangGraph and Amazon Bedrock AgentCore work insurance claims, and human handlers follow, question and sign off their decisions from a web dashboard.

- **Claims agent**: works each claim as a durable graph, pausing when a handler is needed. It can work many claims in parallel.
- **Copilot agent**: a chat assistant for handlers, which acts with the handler's own sign-in.
- **Evaluations**: score the agent against sets of claims with known decisions, with a model as judge of its reasoning.
- **Improvement rounds**: the system proposes changes to the agent, which take effect only once a handler approves them.
- **Safeguards**: claims are screened for embedded instructions, payout rules are enforced in code, and larger payments need a handler's sign-off.

![Demo of the claims queue](recording.gif)

## Architecture

```mermaid
flowchart LR
    handler([Handler]) --> frontend[Dashboard]
    frontend --> api[API]
    frontend -. sign-in .-> cognito[Cognito]
    api --> claims[Claims agent]
    api --> copilot[Copilot]
    claims --> gateway[AgentCore Gateway]
    copilot --> gateway
    gateway --> api
    gateway --> context[Context layer, MCP]
    api --> dynamodb[(DynamoDB)]
    api --> prompts[Bedrock prompts]
    claims --> models[Bedrock models]
    copilot --> models
    api -- judge --> models
```

This is the deployed layout. Without a Gateway, as in local development, the agents call the API and the context layer directly.

## Repository layout

Each directory has its own README with the details.

| Directory | Contents                                                                 |
| --- |--------------------------------------------------------------------------|
| [`agents/`](agents/README.md) | The claims agent and the Copilot                                         |
| [`api/`](api/README.md) | FastAPI backend: claims, payout rules, evaluations and improvement       |
| [`frontend/`](frontend/README.md) | React and TypeScript dashboard                                           |
| [`context/`](context/README.md) | Read-only MCP server for policy wording, claims rules and reference data |
| [`data/`](data/README.md) | Seed records, reference data and evaluation sets                         |
| [`cognito/`](cognito/README.md) | Script that sets up the user pool and handler accounts                   |
| [`cdk/`](cdk/README.md) | AWS CDK app that deploys everything as one stack                         |
| [`docker/`](docker/README.md) | Docker Compose setup for running the app locally                         |
| [`e2e/`](e2e/README.md) | Playwright end-to-end tests                                              |

## Quick start with Docker

This is the simplest way to run the app. It needs only Docker, plus AWS credentials with Bedrock access for anything that calls a model, which AWS charges for.

```sh
docker compose -f docker/docker-compose.yml up --build
```

Open http://localhost:3000 and sign in as `dana.whitfield@undercover.com` with the password `undercover`.

To look around without AWS, use placeholder credentials; see [docker/README.md](docker/README.md).

## Local development

### Prerequisites

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/)
- Node.js 22.22.2+, 24.15+ or 26+
- AWS credentials and a default region, with access to Bedrock, DynamoDB and Cognito
- The two prompts in Bedrock Prompt Management, which [deploying the stack](#deploying-to-aws) creates

### Setup

Local development uses real AWS resources, and by default **shares its DynamoDB tables and user pool with a stack deployed in the same account and region**. Two of the steps below affect that stack:

- `cognito.create_user_pool` resets every handler's password. Pass `--password` to choose it or keep the current one.
- `npm run seed` erases existing claims and other records. Skip it if the deploy has already seeded the tables and you want to keep them.

```sh
uv sync
npm install                           # also installs Git hooks and Chromium for Playwright
uv run -m cognito.create_user_pool    # prints the settings for .env
```

Put the printed settings in a `.env` file in the repository root:

```sh
COGNITO_USER_POOL_ID=...
COGNITO_CLIENT_ID=...
UNDERCOVER_AGENT_CLIENT_ID=...
```

Then seed the records if needed, and start the services:

```sh
npm run seed
npm run dev
```

Open the address that Vite prints, normally http://localhost:5173.

| Service | Port |
| --- | --- |
| Dashboard | 5173 |
| API | 8000 |
| Context layer | 8006 |
| Claims agent | 8080 |
| Copilot | 8081 |

Optional settings are listed in the [API](api/README.md#configuration), [agents](agents/README.md#configuration) and [frontend](frontend/README.md#configuration) READMEs.

## Commands

Run these from the repository root.

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start all services with reloading |
| `npm run seed` | Erase and rebuild the records |
| `npm run build` | Build the dashboard |
| `npm run format` | Format Python and TypeScript |
| `npm run check` | Run every check below |
| `npm run check:python` | Formatting, linting, types and tests for Python |
| `npm run check:infrastructure` | Formatting, linting and tests for the CDK app |
| `npm run check:ts` | Formatting, linting, types and tests for TypeScript |
| `npm run e2e` | Run the end-to-end tests |

The tests use stand-ins for AWS and the models, so they need no AWS account. Python and frontend tests each require 80% coverage.

## Deploying to AWS

With Docker running and AWS credentials configured:

```sh
cd cdk
uv sync
npx aws-cdk bootstrap   # once per account and region
npx aws-cdk deploy
```

The deploy seeds the records, creates the handler accounts, and prints the dashboard's address (`FrontendUrl`) and a command that shows the sign-in password (`PasswordCommand`). `npx aws-cdk destroy` deletes everything, including the data. See [cdk/README.md](cdk/README.md) for details.

The deployed resources cost money while they are in use, so destroy the stack when you are done with it.
