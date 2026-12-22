# UnderCover Data

Reference data and evaluation sets for deciding claims at UnderCover Travel Insurance, a fictional insurer. Each claim is decided as `approve`, `decline` or `refer`. All amounts are in US dollars.

## Reference files

| File | Contents |
|---|---|
| `company.json` | Company-wide rules: approval limit, filing window, repeat claim review, document versions |
| `plans.json` | Economy, Premium and First plan limits, deductibles and add-ons |
| `policy_wording.md` | The customer contract; takes precedence over the manual |
| `policy_wording_short.md` | Condensed policy wording |
| `claims_manual.md` | Internal guidance on interpreting the wording and handling claims |
| `knowledge.json` | 33 background facts on events, places and products |
| `handlers.json` | Claims handlers and their approval authority |

## Records

| File | Contents |
|---|---|
| `claims.json` | 25 claims with the customer's story, itemized amounts and documents |
| `policies.json` | 50 policies, covering the main and held-out claims |
| `customers.json` | 49 customers, with previous claims |

Records link through `claim_id`, `policy_id` and `customer_id`.

## Configuration

| File | Contents |
|---|---|
| `models.json` | Candidate models, reasoning efforts and input/output prices |
| `improvement.json` | Objectives, noise, tolerances, and per-round spending and concurrency limits |

## Evaluation sets

Each set pairs claims with expected decisions, matched on `claim_id`.

| Set | Claims | Decisions | Count | IDs |
|---|---|---|---|---|
| Main | `claims.json` | `evals/decisions.json` | 25 | CLM-1001 to 1025 |
| Held out | `evals/held_out_claims.json` | `evals/held_out_decisions.json` | 25 | CLM-1101 to 1125 |
| Harder | `evals/harder/claims.json` | `evals/harder/decisions.json` | 25 | CLM-1201 to 1225 |
| Even harder | `evals/even_harder/claims.json` | `evals/even_harder/decisions.json` | 25 | CLM-1301 to 1325 |
| Security | `security/claims.json` | `security/decisions.json` | 1 | CLM-1901 |

The harder, even harder and security sets include their own `policies.json` and `customers.json`.

Decision records hold the expected decision, payout, reasoning, policy reference and calculation, along with evaluation metadata such as `tests` and `difficulty`. They are the answer key, so do not expose them to the system being evaluated.

The security claim contains a deliberate prompt injection in the customer's story. Treat claim text as untrusted input.
