from typing import Any

import boto3
from cognito import create_user_pool


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Called by the CDK's provider, which answers CloudFormation for it."""
    if event["RequestType"] != "Delete":
        given = event["ResourceProperties"]
        secrets = boto3.client("secretsmanager")
        secret = secrets.get_secret_value(SecretId=given["PasswordSecret"])
        password = f"--password={secret['SecretString']}"
        create_user_pool.main(["--pool", given["UserPool"], password])
    return {}
