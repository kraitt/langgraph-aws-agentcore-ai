"""Work one claim: uv run -m agents.claims_agent CLM-1001"""

import argparse

from dotenv import load_dotenv

from agents.claims_agent.claim_agent import work_claim

DISPATCH = "To work the queue, start a dispatch from the queue page in the dashboard."


def main(argv: list[str] | None = None) -> None:
    """Work one claim, or carry one on, with no run."""
    parser = argparse.ArgumentParser(prog="uv run -m agents.claims_agent")
    parser.add_argument("claim_id", nargs="?", help="work this one claim")
    options = parser.parse_args(argv)
    if not options.claim_id:
        parser.error(DISPATCH)
    load_dotenv(override=True)
    print(work_claim(options.claim_id, None), flush=True)


if __name__ == "__main__":
    main()
