"""Stand-ins for the AgentCore Gateway and for the context layer's address, each
reached in process with no port."""

import json
from typing import Any

import httpx
from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient

from api import main
from context.server import TOOLS, build_server

URL = "https://gateway.example.com/mcp"
APP = "undercover-app"
CONTEXT = "undercover-context"
DENIED = (
    "Tool Execution Denied: Tool call not allowed due to policy enforcement"
    " [Policy evaluation denied due to undercover_payment_limit]"
)
UNREACHABLE = "http://127.0.0.1:9/mcp"


def operations() -> dict[str, tuple[str, str]]:
    """Each of the app's operations for the agent, with its method and path."""
    return {
        operation["operationId"]: (method, path)
        for path, methods in main.get_agent_api()["paths"].items()
        for method, operation in methods.items()
    }


class InProcess(httpx.AsyncBaseTransport):
    """The context layer's own server, started for each request, as on Lambda."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        app = build_server().streamable_http_app()
        async with app.router.lifespan_context(app):
            return await httpx.ASGITransport(app).handle_async_request(request)


def context_client(auth: httpx.Auth | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=auth, transport=InProcess())


class Gateway:
    """An MCP server whose tools are the app's operations and the context layer's
    tools, named as the Gateway names them. It keeps each call and each request's
    headers, and denies the tools in `denied` as a Policy does."""

    def __init__(self, app: TestClient) -> None:
        self.app = app
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.headers: list[httpx.Headers] = []
        self.denied: set[str] = set()

    def client(self, auth: httpx.Auth | None) -> httpx.AsyncClient:
        return httpx.AsyncClient(auth=auth, transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.headers.append(request.headers)
        message = json.loads(request.content)
        if "id" not in message:
            return httpx.Response(202)
        answer = self.answer(message["method"], message.get("params") or {})
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": message["id"], **answer}
        )

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            result = {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "undercover-gateway", "version": "1"},
            }
            return {"result": result}
        if method == "tools/list":
            tools = [
                {"name": f"{APP}___{name}", "inputSchema": {"type": "object"}}
                for name in operations()
            ] + [
                {
                    "name": f"{CONTEXT}___{each.__name__}",
                    "inputSchema": {"type": "object"},
                }
                for each in TOOLS
            ]
            return {"result": {"tools": tools}}
        name, given = params["name"], params["arguments"]
        self.calls.append((name, given))
        if name in self.denied:
            return {"error": {"code": -32002, "message": DENIED}}
        target, tool = name.split("___")
        if target == CONTEXT:
            return {"result": self.look_up(tool, given)}
        return {"result": self.call(tool, given)}

    def look_up(self, tool: str, given: dict[str, Any]) -> dict[str, Any]:
        [found] = [each for each in TOOLS if each.__name__ == tool]
        try:
            return {"content": [{"type": "text", "text": found(**given)}]}
        except ValueError as exc:
            text = f"Error executing tool {tool}: {exc}"
            return {"content": [{"type": "text", "text": text}], "isError": True}

    def call(self, operation: str, given: dict[str, Any]) -> dict[str, Any]:
        method, path = operations()[operation]
        rest = {k: v for k, v in given.items() if f"{{{k}}}" not in path}
        address = path.format(**given)
        reply = (
            self.app.request(method, address, params=rest)
            if method == "get"
            else self.app.request(method, address, json=rest)
        )
        if reply.is_success:
            return {"content": [{"type": "text", "text": reply.text}]}
        text = (
            f"Client error: API request failed with status: {reply.status_code}"
            f" - {reply.text}"
        )
        return {"content": [{"type": "text", "text": text}], "isError": True}


class Memory:
    """AgentCore Memory, as boto3's client gives it. It keeps each event and each
    search, and finds the records, by their namespaces, under a search's path."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.searches: list[dict[str, Any]] = []
        self.records: dict[str, str] = {}
        self.down = False

    def texts(self) -> list[str]:
        return [
            event["payload"][0]["conversational"]["content"]["text"]
            for event in self.events
        ]

    def reach(self) -> None:
        if self.down:
            raise EndpointConnectionError(endpoint_url="https://memory.example")

    def create_event(self, **event: Any) -> None:
        self.reach()
        self.events.append(event)

    def retrieve_memory_records(self, **search: Any) -> dict[str, Any]:
        self.reach()
        self.searches.append(search)
        found = [
            {
                "memoryRecordId": f"mem-{n}",
                "content": {"text": text},
                "namespaces": [at],
            }
            for n, (at, text) in enumerate(self.records.items())
            if at.startswith(f"{search['namespacePath']}/")
        ]
        return {"memoryRecordSummaries": found}
