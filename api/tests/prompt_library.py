"""A stand-in for Amazon Bedrock Prompt Management, which moto doesn't have: our two
prompts as a deploy leaves them, with Bedrock's limit on versions. It sits beneath
boto3, so boto3 still checks each request and reads each reply. The end-to-end tests
serve it over HTTP: uv run -m api.tests.prompt_library 8010"""

import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from botocore.awsrequest import AWSResponse
from moto.core.botocore_stubber import MockRawResponse

FILES = Path(__file__).parents[2] / "cdk" / "prompts"
IDS = {"claim": "CLAIMPROMP", "recipe": "RECIPEPROM"}
DEPLOYED = "2026-01-01T00:00:00+00:00"
MOST = 10  # Versions of a prompt, which AWS doesn't raise.
PATH = re.compile(r"/prompts/(?:(?P<id>[^/]+)/?)?(?P<versions>versions)?")


def shipped(prompt: str) -> str:
    return (FILES / f"{prompt}.md").read_text(encoding="utf-8")


class Refused(Exception):
    def __init__(self, status: int, kind: str) -> None:
        super().__init__(kind)
        self.status, self.kind = status, kind


@dataclass
class Prompt:
    prompt: str
    draft: str
    last: int = 0
    versions: dict[int, dict[str, str]] = field(default_factory=dict)

    def described(self, version: str, **found: Any) -> dict[str, Any]:
        """A version, or the draft, as Bedrock describes it."""
        at = found.get("createdAt", DEPLOYED)
        return {
            "id": IDS[self.prompt],
            "arn": f"arn:aws:bedrock:eu-west-2:123456789012:prompt/{IDS[self.prompt]}",
            "name": f"undercover-{self.prompt}",
            "version": version,
            "createdAt": at,
            "updatedAt": at,
            **{k: v for k, v in found.items() if k == "description"},
        }

    def full(self, version: str, text: str, **found: Any) -> dict[str, Any]:
        body = {"text": {"text": text}}
        variant = {
            "name": "text",
            "templateType": "TEXT",
            "templateConfiguration": body,
        }
        return {**self.described(version, **found), "variants": [variant]}

    def publish(self, note: str | None = None, at: str | None = None) -> dict[str, Any]:
        """Publish the draft, as anyone may."""
        if len(self.versions) >= MOST:
            raise Refused(402, "ServiceQuotaExceededException")
        self.last += 1
        made = {"text": self.draft, "createdAt": at or datetime.now(UTC).isoformat()}
        self.versions[self.last] = made | ({"description": note} if note else {})
        return self.full(str(self.last), **self.versions[self.last])


class Library:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.refuse: Callable[[str], None] = lambda operation: None
        self.prompts = {name: Prompt(name, shipped(name)) for name in IDS}
        for prompt in self.prompts.values():
            prompt.publish("Shipped with UnderCover, sha256 0", DEPLOYED)

    def __getitem__(self, name: str) -> Prompt:
        return self.prompts[name]

    def publish(self, name: str, text: str, note: str | None = None) -> int:
        """Publish a text outside the app, as someone does in the Bedrock console."""
        self[name].draft = text
        return int(self[name].publish(note)["version"])

    def find(self, name: str) -> Prompt:
        for prompt, number in IDS.items():
            if name == number or name.endswith(f"/{number}"):
                return self[prompt]
        raise Refused(404, "ResourceNotFoundException")

    def answer(self, method: str, url: str, body: bytes) -> dict[str, Any]:
        parts = urlsplit(url)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        found = PATH.fullmatch(parts.path)
        assert found, url
        given = json.loads(body) if body else {}
        prompt = self.find(unquote(found["id"])) if found["id"] else None
        operation = f"{method}{' versions' if found['versions'] else ''}"
        self.calls.append(operation)
        self.refuse(operation)
        if prompt is None:
            return self.listing(query)
        if operation == "PUT":
            [variant] = given["variants"]
            prompt.draft = variant["templateConfiguration"]["text"]["text"]
            return prompt.full("DRAFT", prompt.draft)
        if operation == "POST versions":
            return prompt.publish(given.get("description"))
        version = query.get("promptVersion", "DRAFT")
        if version == "DRAFT":
            assert method == "GET", "The app never deletes a prompt"
            return prompt.full("DRAFT", prompt.draft)
        if int(version) not in prompt.versions:
            raise Refused(404, "ResourceNotFoundException")
        if method == "DELETE":
            del prompt.versions[int(version)]
            return {"id": IDS[prompt.prompt], "version": version}
        return prompt.full(version, **prompt.versions[int(version)])

    def listing(self, query: dict[str, str]) -> dict[str, Any]:
        """Every prompt's draft, or with a prompt named, its draft and its versions."""
        if "promptIdentifier" not in query:
            found = [each.described("DRAFT") for each in self.prompts.values()]
            return {"promptSummaries": found}
        prompt = self.find(query["promptIdentifier"])
        versions = [
            prompt.described(str(number), **each)
            for number, each in reversed(prompt.versions.items())
        ]
        return {"promptSummaries": [prompt.described("DRAFT"), *versions]}

    def reply(self, method: str, url: str, body: bytes) -> tuple[int, dict, bytes]:
        kind = {"Content-Type": "application/json"}
        try:
            return 200, kind, json.dumps(self.answer(method, url, body)).encode()
        except Refused as exc:
            reason = json.dumps({"message": f"Refused: {exc.kind}"}).encode()
            return exc.status, {**kind, "x-amzn-ErrorType": exc.kind}, reason

    def stand_beneath(self, client: Any) -> None:
        """Answer a boto3 client in Bedrock's place."""

        def send(request: Any, **_: Any) -> AWSResponse:
            status, headers, body = self.reply(
                request.method, request.url, request.body or b""
            )
            return AWSResponse(request.url, status, headers, MockRawResponse(body))

        client.meta.events.register_first("before-send.bedrock-agent", send)


def serve(port: int) -> None:
    library = Library()

    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            if self.path == "/health":
                status, headers, reply = 200, {}, b"{}"
            else:
                status, headers, reply = library.reply(self.command, self.path, body)
            self.send_response(status)
            for name, value in {**headers, "Content-Length": len(reply)}.items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(reply)

        do_GET = do_PUT = do_POST = do_DELETE = respond

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]))
