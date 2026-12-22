from typing import Any

from api import db, store, upgrade


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Called by the CDK's provider, which answers CloudFormation for it: near the start
    of a deploy to seed the records, and at its end to upgrade an earlier install's,
    which the seed leaves for it."""
    if event["RequestType"] == "Delete":
        return {}
    found = db.version()
    if event["ResourceType"] == "Custom::Upgrade":
        if found == upgrade.FROM:
            upgrade.run()
            print(f"Moved the prompts of {store.where()} to Amazon Bedrock")
    elif found not in {db.VERSION, upgrade.FROM}:
        count = db.seed()
        print(f"Seeded {count} claims into {store.where()}")
    return {}
