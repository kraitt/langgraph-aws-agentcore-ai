# Cognito

`create_user_pool.py` sets up the AWS Cognito user pool that the handlers and the agent sign in to. It creates whatever is missing:

- The `undercover-handlers` user pool, with self sign-up and self-service password resets turned off
- A domain for the pool, where the agent gets its tokens
- The `undercover/agent` scope, which marks a token as the agent's
- The `undercover-frontend` app client for the dashboard, with no secret
- The `undercover-agent` app client for the agent, which uses the client credentials flow
- An account for each handler in `data/handlers.json`, with their email as the username

## Usage

Run from the project root, with AWS credentials and a region configured:

```sh
uv run -m cognito.create_user_pool
```

| Option | Description |
| --- | --- |
| `--password '<password>'` | Use this password for every handler instead of generating one. It is not printed. |
| `--pool <id>` | Use this existing pool instead of finding or creating `undercover-handlers`. |

`cdk deploy` runs the script as its last step, passing the stack's own pool with `--pool`.

## Passwords and secrets

- All handlers share one password. A generated password is printed once and not stored anywhere else, so note it down.
- Every run resets every handler's password. To keep the current one, pass it with `--password`.
- The agent client's secret is never printed. The agent reads it from Cognito.

## Tests

The tests run offline against [moto](https://github.com/getmoto/moto), so they need no AWS account. From the project root:

```sh
export AWS_DEFAULT_REGION=[region]
uv run pytest cognito/tests
```
