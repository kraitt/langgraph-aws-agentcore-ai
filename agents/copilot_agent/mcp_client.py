"""The Copilot's MCP client, over streamable HTTP, for its synchronous graph: a server's
tools for its model, through LangChain's MCP adapters."""

import asyncio
from collections.abc import Coroutine
from typing import Any

import httpx
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import StreamableHttpConnection
from mcp.shared.exceptions import McpError

TIMEOUT = 60


class ToolFailed(Exception):
    """The tool answered with an error, whose text this holds."""


class ServerRefused(Exception):
    """The server itself refused the call, before the tool saw it."""


def client(auth: httpx.Auth | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=auth, timeout=TIMEOUT)


def run[Result](work: Coroutine[Any, Any, Result]) -> Result:
    """Run async work on an event loop of its own. asyncio.run would leave the main
    thread without the loop it had. The session's task groups wrap an error in
    groups, so the error itself is raised in their place."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(work)
    except ExceptionGroup as group:
        error: Exception = group
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        raise error from None
    finally:
        loop.close()


def tools(url: str, auth: httpx.Auth | None, only: str = "") -> list[BaseTool]:
    """A server's tools whose names start with only, listed with MultiServerMCPClient.
    Each calls the server in a session of its own, synchronously, on an event loop of
    its own. A tool's error, or the server's own refusal, is raised."""

    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
    ) -> httpx.AsyncClient:
        return client(auth)

    connection: StreamableHttpConnection = {
        "transport": "streamable_http",
        "url": url,
        "httpx_client_factory": factory,
    }
    if auth is not None:
        connection["auth"] = auth  # The adapters hand the factory only this auth.
    server = MultiServerMCPClient({"server": connection}, handle_tool_errors=False)
    listed = run(server.get_tools())
    return [synchronous(tool) for tool in listed if tool.name.startswith(only)]


def synchronous(tool: BaseTool) -> BaseTool:
    """The same tool, with a synchronous body that runs its own call, raising
    ToolFailed for an error the tool gives and ServerRefused for the server's own."""

    def call_it(**inputs: Any) -> Any:
        try:
            return run(tool.ainvoke(inputs))
        except ToolException as exc:
            raise ToolFailed(str(exc)) from exc
        except McpError as exc:
            raise ServerRefused(str(exc)) from exc

    return StructuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema or {},
        func=call_it,
    )
