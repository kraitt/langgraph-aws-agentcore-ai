# UnderCover infrastructure

AWS CDK app (Python) that deploys UnderCover, its claims app, frontend and agents, as one CloudFormation stack named `UnderCover`.

## What it deploys

- **App and frontend**: container-image Lambda functions behind an API Gateway HTTP API. `/api/*` goes to the app, everything else to the frontend. A separate function URL handles finishing a run, which can take longer than the HTTP API's 30-second limit.
- **Agents**: the claims agent and the Copilot on Bedrock AgentCore Runtime, each with its own memory. A Bedrock guardrail covers the Copilot's model calls.
- **Gateway**: an AgentCore Gateway that exposes the app and the context layer as tools. Its Cedar policies include a block on payments over $1,000.
- **Data and prompts**: DynamoDB tables, seeded on deploy, and prompts in Bedrock Prompt Management.
- **Sign-in**: a Cognito user pool, with handler accounts created on deploy and a generated password in Secrets Manager.
- **Cleanup**: custom resources that delete the stack's container images and leftover log groups when it is destroyed.

## Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js, for the CDK CLI
- Docker, running and able to build `linux/arm64` images
- [AWS CDK](https://aws.amazon.com/cdk/)
- AWS credentials and a default region where Bedrock AgentCore is available
- The full repository: the build reads code and data from the parent directory
- Relevant permissions configured for the AWS account that deploys the cdk stack. [iam.md](https://github.com/kraitt/langgraph-aws-agentcore-ai/blob/main/cdk/iam.md)

## Usage

Run from this directory:

```sh
uv sync
cdk bootstrap   # once per account and region
cdk deploy
cdk destroy     # deletes everything, including the data
```

Every CDK command that synthesizes the stack also recreates `build/`, so don't edit files there.

### Signing in

The deploy prints several outputs. Open `FrontendUrl`, and run the command in `PasswordCommand` to get the password shared by all handler accounts. The accounts are listed in `../data/handlers.json`.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format .
```

## Layout

| Path | Contents |
| --- | --- |
| `app.py` | CDK entry point |
| `stacks/` | The stack and its constructs; `packages.py` assembles the image build folders |
| `handlers/` | Lambda handlers for custom resources and for serving the frontend |
| `policies/` | IAM policies for the app and the agents |
| `prompts/` | Initial text of the managed prompts |
| `tests/` | Stack template and handler tests |
| `build/`, `cdk.out/` | Generated |
