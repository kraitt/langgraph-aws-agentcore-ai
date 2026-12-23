# UnderCover Travel Insurance Claims Processing

This repository is inspired by the following repositories:
- https://github.com/ed-donner/undercover (from [Ed Donner's](https://github.com/ed-donner) [Udemy course](https://github.com/aws-solutions-library-samples/guidance-for-multi-agent-orchestration-using-bedrock-agentcore-on-aws))
- https://github.com/aws-solutions-library-samples/guidance-for-multi-agent-orchestration-using-bedrock-agentcore-on-aws

A claims platform for UnderCover Travel Insurance, a fictional insurer. AI agents built with LangGraph and Amazon Bedrock AgentCore work insurance claims, and human handlers follow, question and sign off their decisions from a web frontend.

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
| [`agents/`](agents/README.md) | The claims agent and the copilot agent                                   |
| [`api/`](api/README.md) | FastAPI backend: claims, payout rules, evaluations and improvement       |
| [`frontend/`](frontend/README.md) | React and TypeScript dashboard                                           |
| [`context/`](context/README.md) | Read-only MCP server for policy wording, claims rules and reference data |
| [`data/`](data/README.md) | Seed records, reference data and evaluation sets                         |
| [`cognito/`](cognito/README.md) | Script that sets up the user pool and handler accounts                   |
| [`cdk/`](cdk/README.md) | AWS CDK app that deploys everything as one stack                         |
| [`docker/`](docker/README.md) | Docker Compose setup for running the app locally                         |
| [`e2e/`](e2e/README.md) | Playwright end-to-end tests                                              |

## Prerequisites

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/)
- Node.js 22.22.2+, 24.15+ or 26+
- [AWS CDK](https://aws.amazon.com/cdk/)
- AWS credentials and a default region, with access to Bedrock, DynamoDB and Cognito
- Relevant permissions configured for the AWS account that deploys the cdk stack. [iam.md](https://github.com/kraitt/langgraph-aws-agentcore-ai/blob/main/cdk/iam.md)
- A running docker daemon

## Quick start for local deployment

- Clone this repository
- Run `uv sync` to create a virtual env
- Run `npm install` to install frontend packages
- Run `export AWS_REGION=[region]`
- Run `export AWS_DEFAULT_REGION=[region]`
- Run `aws login --profile default`
- Run `docker compose -f docker/docker-compose.yml up --build` to bring up the system
- Access [http://localhost:3000](http://localhost:3000) with 'dana.whitfield@undercover.com' and password 'undercover'
- Run `docker compose -f docker/docker-compose.yml down -v` to tear down the system
- Available bedrock models are configured in [data/models.json](https://github.com/kraitt/langgraph-aws-agentcore-ai/blob/main/data/models.json)

## Quick start for AWS deployment

- Clone this repository
- Run `uv sync` to create a virtual env
- Run `npm install` to install frontend packages
- Run `export AWS_REGION=[region]`
- Run `export AWS_DEFAULT_REGION=[region]`
- Run `aws login --profile default`
- Run `cd cdk`
- Run `cdk bootstrap`. This only needs to be run once per account to setup your account for cdk (cloudformation) deployments.
- Run `cdk deploy`. Deployment takes approx. 10 mins.
- Check the outputs from `cdk deploy`. It will contain the frontend url and a command to obtain the generated password from aws secrets manager.
- Navigate to the frontend url and login with 'dana.whitfield@undercover.com' and the password obtained through above command.
- Tear down the system with `cdk destroy`
- Available bedrock models are configured in [data/models.json](https://github.com/kraitt/langgraph-aws-agentcore-ai/blob/main/data/models.json)

## Amazon Bedrock AgentCore

The following Amazon Bedrock (AgentCore) capabilities are being used:
- [AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agents-tools-runtime.html)
- [AgentCore Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway.html)
- [Bedrock Prompt Management](https://aws.amazon.com/bedrock/prompt-management/)
- [Bedrock Guardrails](https://aws.amazon.com/bedrock/guardrails/)
- [AgentCore Memory](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/memory.html)
- [AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html)