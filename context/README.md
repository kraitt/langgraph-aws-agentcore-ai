# UnderCover Context Layer

A read-only MCP server that gives the claim agent UnderCover's policy wording, claims rules and reference data. Every answer is JSON and names the source files it came from, with their owner and last review date.

## Running

Run from the repo root (the parent of this directory), since the code imports itself as the `context` package:

```sh
uv run -m context
```

The server listens at `http://127.0.0.1:8006/mcp` over streamable HTTP.

## Tools

| Tool | Returns |
| --- | --- |
| `lookup_term(term)` | A term's definition and the wording sections it comes from |
| `describe_fields(record)` | Field meanings for a `claim`, `policy` or `previous_claim` |
| `get_plan(plan)` | Limits, waiting periods and deductible for `economy`, `premium` or `first`, plus the add-ons |
| `get_claim_rules()` | Filing window, look-back, repeat claims and meals rules |
| `search_reference_data(query)` | Outside facts about events, places and products |
| `search_documents(query)` | Matching sections of the wording and the manual, without their text |
| `read_section(document, number)` | One section of `policy_wording` or `claims_manual` in full |

Searches ignore case and match only text that contains every word of the query.

## Files

| File | Contents |
| --- | --- |
| `server.py` | The tools, the server and the Lambda handler |
| `files.py` | Loads and parses the data files |
| `policy_wording.md` | The published policy wording |
| `claims_manual.md` | The internal claims handling manual |
| `plans.yaml` | Plans and add-ons |
| `claim_rules.yaml` | Rules applied to every claim |
| `glossary.yaml` | Terms defined in the wording |
| `data_dictionary.yaml` | Record and field descriptions |
| `reference_data.yaml` | Facts from outside providers |

## Editing the data

- The data files are read once at startup, so restart the server after a change.
- Each file needs its `source` block. In the two documents it sits in the front matter.
- Document sections are split on headings of the form `## 1. Title`, so keep that format.
- `plans.yaml` also seeds the app's payout rules, so changes there reach beyond this server.

## Tests

From the repo root:

```sh
export AWS_DEFAULT_REGION=[region]
uv run pytest context/tests
```

## Deployment

The `Dockerfile` packages the server for AWS Lambda (Python 3.12, ARM64), with `context.server.handler` as the entry point. `cdk deploy` builds it from a folder prepared by `cdk/stacks/packages.py`, not from this directory. The handler turns off FastMCP's host check and relies on the Function URL's IAM auth, so do not expose it without that auth.
