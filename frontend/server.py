"""The dashboard on AWS Lambda: its build's files, behind a Function URL of their own.
It needs no packages, and the page calls the backend at its own address."""

import base64
import mimetypes
from pathlib import Path
from typing import Any

BUILD = Path(__file__).parent / "dist"


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Serve a file of the dashboard's build at its own path, or else its page."""
    # Looking the path up among the build's own files means no path can leave it.
    files = {
        f"/{file.relative_to(BUILD).as_posix()}": file
        for file in BUILD.rglob("*")
        if file.is_file()
    }
    file = files.get(event["rawPath"], files["/index.html"])
    kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    return {
        "statusCode": 200,
        "headers": {"content-type": kind},
        "body": base64.b64encode(file.read_bytes()).decode(),
        "isBase64Encoded": True,
    }
