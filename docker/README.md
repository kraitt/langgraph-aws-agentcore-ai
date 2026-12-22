# UnderCover in Docker

The whole app on one machine. From the root of the repo:

```bash
docker compose -f docker/docker-compose.yml up --build
```

Open http://localhost:3000 and sign in as `dana.whitfield@undercover.com`, or another handler in `data/handlers.json`, with the password `undercover`.

## What runs

| Service | What it is |
| --- | --- |
| `frontend` | The dashboard's build on nginx, which passes `/api` to `api`. http://localhost:3000 |
| `api` | The backend |
| `agent` | The claim agent |
| `copilot` | The Copilot |
| `context` | The context layer, an MCP server |
| `dynamodb` | DynamoDB Local, for the records and the agents' checkpoints |
| `cognito` | A stand-in for the user pool, `e2e/cognito.mjs`. http://localhost:8014 |
| `prompts` | A stand-in for Bedrock Prompt Management, holding `cdk/prompts/` |
| `seed` | Fills the records on the first start, then exits. "Exited (0)" is normal |

`docker/services/` has the few lines that fit the code to containers. No code outside `docker/` is changed.

## The models need AWS

The agents and the evaluations' judge call their models on Amazon Bedrock, which has no local copy and **which AWS charges for**. `api`, `agent` and `copilot` use, in order:

1. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN`, from your shell or `docker/.env`
2. the profile `AWS_PROFILE`, or the default one, in `~/.aws`, which they get read-only

An SSO or `aws login` session can't be renewed through a read-only folder. If calls fail once it expires, sign in again on your machine, or set `AWS_DIR_READ_ONLY=false`.

To look around without AWS, set `AWS_ACCESS_KEY_ID=local` and `AWS_SECRET_ACCESS_KEY=local`. Everything works except what asks a model. Some credentials are always needed, even placeholders, since the AWS SDK won't call DynamoDB Local without them.

## Settings

Copy `docker/env.example` to `docker/.env` to change the region, credentials, ports or password. The `.env` at the root of the repo isn't read. Left out here: the Gateway, and by default the Memories and the Copilot's guardrail, which only a deploy to AWS makes.

## Day to day

Run these from `docker/`:

```bash
docker compose logs -f api agent copilot   # follow the logs
docker compose up --build -d               # after changing code
docker compose down                        # stop, and keep the records
docker compose down -v                     # stop, and delete the records and prompt versions
```

After a change to `cdk/prompts/` or `data/`, use `down -v` first: the volumes keep what they were first filled with. After `cognito` restarts, sign in again, since it signs with a new key.

The stand-in accepts a known password, so the ports are open to this machine only. This isn't for deployment; that's `cdk/`.
