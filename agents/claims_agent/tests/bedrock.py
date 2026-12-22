"""A stand-in for Bedrock's ConverseStream API, which the agent's tests use in place of
Bedrock, and the pieces of its replies."""

import json
import struct
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from zlib import crc32

import pytest

from agents.claims_agent import harness

TOKENS = {
    "inputTokens": 500,
    "cacheWriteInputTokens": 500,
    "cacheReadInputTokens": 1000,
    "outputTokens": 100,
    "totalTokens": 2100,
}


def framed(headers: dict[str, str], payload: dict[str, Any]) -> bytes:
    """One event in the binary format of AWS's event streams: the lengths and their
    checksum, the headers, the payload as JSON, and a checksum of it all."""
    head = b"".join(
        bytes([len(name)])
        + name.encode()
        + b"\x07"
        + struct.pack(">H", len(value))
        + value.encode()
        for name, value in headers.items()
    )
    body = json.dumps(payload).encode()
    event = struct.pack(">II", len(head) + len(body) + 16, len(head))
    event += struct.pack(">I", crc32(event)) + head + body
    return event + struct.pack(">I", crc32(event))


def event(name: str, payload: dict[str, Any]) -> bytes:
    return framed({":message-type": "event", ":event-type": name}, payload)


def failing(name: str) -> bytes:
    """An error that comes once the stream has started."""
    return framed(
        {":message-type": "exception", ":exception-type": name}, {"message": "Sorry"}
    )


def thinks(index: int) -> list[bytes]:
    parts = [{"text": "Let me look."}, {"signature": "sealed"}]
    return [
        event(
            "contentBlockDelta",
            {"contentBlockIndex": index, "delta": {"reasoningContent": part}},
        )
        for part in parts
    ]


def says(index: int, *parts: str) -> list[bytes]:
    return [
        event(
            "contentBlockDelta",
            {"contentBlockIndex": index, "delta": {"text": part}},
        )
        for part in parts
    ]


def calls(index: int, city: str) -> list[bytes]:
    """A call of the weather tool, its input in two parts."""
    return called(index, "weather", '{"city": ', f'"{city}"}}')


def called(index: int, name: str, *parts: str) -> list[bytes]:
    """A tool call, its input in parts."""
    started = {"toolUse": {"toolUseId": f"call_{index}", "name": name}}
    return [
        event("contentBlockStart", {"contentBlockIndex": index, "start": started}),
        *(
            event(
                "contentBlockDelta",
                {"contentBlockIndex": index, "delta": {"toolUse": {"input": part}}},
            )
            for part in parts
        ),
        event("contentBlockStop", {"contentBlockIndex": index}),
    ]


class Bedrock:
    """Stands in for Bedrock's ConverseStream API: keeps each request's path, headers
    and body, and answers with the next reply in its script."""

    def __init__(self):
        self.requests = []
        self.script = []

    def streams(self, *events: bytes):
        started = event("messageStart", {"role": "assistant"})
        self.script.append((200, {}, started + b"".join(events)))

    def replies(self, *blocks: list[bytes], stop: str = "end_turn"):
        self.streams(
            *(part for block in blocks for part in block),
            event("messageStop", {"stopReason": stop}),
            event("metadata", {"usage": TOKENS, "metrics": {"latencyMs": 1}}),
        )

    def refuses(self, status: int, name: str):
        self.script.append((status, {"x-amzn-ErrorType": name}, b'{"message": "No"}'))


def serve(monkeypatch: pytest.MonkeyPatch) -> Iterator[Bedrock]:
    """Serve a stand-in on a port of its own, which every Bedrock client calls."""
    stand_in = Bedrock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            stand_in.requests.append((self.path, dict(self.headers), body))
            status, headers, reply = stand_in.script.pop(0)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", address)
    for name in ["AWS_REGION", "AWS_BEARER_TOKEN_BEDROCK"]:
        monkeypatch.delenv(name, raising=False)
    harness.bedrock.cache_clear()
    yield stand_in
    harness.bedrock.cache_clear()
    server.shutdown()
    server.server_close()
