# UnderCover Agents

The two AI agents of UnderCover Travel Insurance, built with LangGraph and Amazon Bedrock (by default, Claude Sonnet 4.6 at medium effort for claims and Nova 2 Lite for the Copilot) and served as separate Amazon Bedrock AgentCore apps.

| Package | Purpose | Local port |
| --- | --- | --- |
| `claims_agent` | Works insurance claims, dispatches the queue, runs evaluations and proposes improvements | 8080 |
| `copilot_agent` | Assists claims handlers in conversation, acting with the handler's own sign-in | 8081 |

The agents share no code. Each reaches claims and other records only through the UnderCover backend API.

## Claims agent

- `claim_agent.py`: works one claim as a durable graph, pausing when a handler is needed
- `screening.py`: checks each claim for embedded instructions before the agent sees it
- `dispatcher.py`: works many claims in parallel, for a dispatch or an evaluation
- `improver.py`: runs improvement rounds; its proposals take effect only after a handler approves them
- `tools.py`: the agent's tools, called through the AgentCore Gateway (`gateway.py`) or directly (`direct.py`)
- `identity.py`: the agent's own Cognito sign-in

## Copilot agent

- `graph.py`: the conversation graph
- `turns.py`: runs a turn from the handler's message to the answer
- `tools.py`: tools for claims, customers, dispatches, evaluations and sign-offs
- `criteria.py`: checks the pilot's success criteria in code
- `model.py`, `instructions.md`: the model, its optional guardrail and its instructions

In both packages, `harness.py` holds the model and persistence code, `memory.py` handles AgentCore Memory, and `entrypoint.py` is the AgentCore app.

## Running

Run commands from the parent directory, since modules are imported as `agents.*`. The backend must be running, and AWS credentials with Bedrock access are required.

```sh
npm run dev                                  # serve the agents locally
uv run -m agents.claims_agent CLM-1001       # work a single claim
```

Each app takes a JSON payload at `/invocations`, naming an `operation`, and reports its status at `/ping`. Work is accepted at once and runs in the background.

| App           | Operations |
|---------------| --- |
| Claims agent  | `health`, `resume_claim`, `work_run`, `work_round`, `carry_round_on` |
| Copilot agent | `health`, `take_turn`, `answer_confirmation` |

On AgentCore Runtime, each package's `Dockerfile` builds its image.

## Configuration

The main environment variables:

| Variable | Purpose |
| --- | --- |
| `UNDERCOVER_AGENT_CLIENT_ID` | Cognito app client of the claims agent (required by its app) |
| `UNDERCOVER_API` | Backend URL, default `http://localhost:8000` |
| `UNDERCOVER_FINISH_API` | Backend URL for long judging requests, default `UNDERCOVER_API` |
| `UNDERCOVER_CONTEXT` | Context layer MCP URL, default `http://127.0.0.1:8006/mcp` |
| `UNDERCOVER_GATEWAY_URL` | AgentCore Gateway URL |
| `UNDERCOVER_CLAIMS_MEMORY_ID` | AgentCore Memory of the claims agent |
| `UNDERCOVER_COPILOT_MEMORY_ID` | AgentCore Memory of the Copilot (optional) |
| `UNDERCOVER_COPILOT_GUARDRAIL_ID`, `UNDERCOVER_COPILOT_GUARDRAIL_VERSION` | Bedrock guardrail of the Copilot (optional, set both) |

## Tests

```sh
export AWS_DEFAULT_REGION=[region]
uv run pytest agents
```

The tests run offline, with stand-ins for AWS and Bedrock. They also use the sibling `api` package, and `test_boundaries.py` in each agent enforces its module boundaries.
