import base64
import os
from typing import Any

from frontend import server

SETTINGS = {
    b"__USER_POOL_ID__": os.environ["USER_POOL_ID"].encode(),
    b"__CLIENT_ID__": os.environ["CLIENT_ID"].encode(),
}


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    reply = server.handler(event, context)
    body = base64.b64decode(reply["body"])
    for placeholder, value in SETTINGS.items():
        body = body.replace(placeholder, value)
    return {**reply, "body": base64.b64encode(body).decode()}
